"""PySpark version of features.batch_features: profiles many batches in one Spark job.

On Windows, Spark needs Hadoop's winutils.exe to read files. To avoid that, files are
read with pandas and handed to Spark; all the counting runs in Spark.
On Linux or a cluster, use read_with_spark=True to read files with Spark directly.
"""
import os
import re
import sys
from pathlib import Path

import pandas as pd
import pyspark
from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import StringType, StructField, StructType

from pipeline.healing.features import FEATURES
from pipeline.quality import FORMATS
from pipeline.transformation import ORDER_COLUMNS


def spark_session(app_name="autoheal"):
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    os.environ.setdefault("PYSPARK_DRIVER_PYTHON", sys.executable)
    os.environ.setdefault("SPARK_LOCAL_IP", "127.0.0.1")
    # set explicitly: PySpark's own lookup breaks on folder names with spaces ("final year project")
    os.environ.setdefault("SPARK_HOME", str(Path(pyspark.__file__).parent))
    builder = SparkSession.builder.master("local[*]").appName(app_name)
    builder = builder.config("spark.ui.enabled", "false")
    builder = builder.config("spark.ui.showConsoleProgress", "false")
    builder = builder.config("spark.driver.host", "127.0.0.1")
    builder = builder.config("spark.driver.bindAddress", "127.0.0.1")
    builder = builder.config("spark.sql.execution.arrow.pyspark.enabled", "true")
    builder = builder.config("spark.sql.shuffle.partitions", "8")
    spark = builder.getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    return spark


def load_orders(spark, files, read_with_spark=False):
    """All files as one Spark table (every column as text) plus a batch_date column."""
    if read_with_spark:
        paths = [str(f) for f in files]
        table = spark.read.option("header", True).csv(paths)
        return table.withColumn("batch_date", F.regexp_extract(F.input_file_name(), r"(\d{4}-\d{2}-\d{2})", 1))

    frames = []
    for f in files:
        one = pd.read_csv(f, dtype=str).reindex(columns=ORDER_COLUMNS)
        one["batch_date"] = re.search(r"\d{4}-\d{2}-\d{2}", Path(f).name).group()
        frames.append(one)
    data = pd.concat(frames, ignore_index=True)
    data = data.astype(object).where(data.notna(), None)
    fields = []
    for c in data.columns:
        fields.append(StructField(c, StringType()))
    return spark.createDataFrame(data, schema=StructType(fields))


def is_missing(c):
    return F.col(c).isNull() | (F.trim(F.col(c)) == "")


def is_valid(c):
    return F.col(c).rlike("^(?:" + FORMATS[c] + ")$")


def batch_features_spark(table, rates):
    """Same numbers as features.batch_features, one row per batch_date."""
    # currency -> rate, as a Spark map
    map_items = []
    for currency in rates:
        map_items.append(F.lit(currency))
        map_items.append(F.lit(float(rates[currency])))
    rate_map = F.create_map(*map_items)

    price_usd = F.when(is_valid("unit_price") & rate_map[F.col("currency")].isNotNull(),
                       F.col("unit_price").cast("double") / rate_map[F.col("currency")])
    qty = F.when(is_valid("quantity"), F.col("quantity").cast("double"))

    # add up missing and invalid cells over all columns
    nulls = None
    invalid = None
    for c in ORDER_COLUMNS:
        missing_count = F.sum(is_missing(c).cast("int"))
        invalid_count = F.sum((~is_missing(c) & ~is_valid(c)).cast("int"))
        if nulls is None:
            nulls = missing_count
            invalid = invalid_count
        else:
            nulls = nulls + missing_count
            invalid = invalid + invalid_count

    totals = table.groupBy("batch_date").agg(
        F.count(F.lit(1)).alias("row_count"),
        nulls.alias("nulls"),
        invalid.alias("invalid"),
        F.avg(price_usd).alias("mean_price_usd"),
        F.avg(qty).alias("mean_quantity"),
        F.countDistinct("customer_id").alias("distinct_customers"),
        F.sum((F.col("status") == "completed").cast("int")).alias("completed"),
    )
    group_columns = ["batch_date"] + ORDER_COLUMNS
    dupes = table.groupBy(*group_columns).count()
    dupes = dupes.groupBy("batch_date").agg(F.sum(F.col("count") - 1).alias("duplicates"))
    data = totals.join(dupes, "batch_date", "left").toPandas()
    data = data.sort_values("batch_date").reset_index(drop=True)

    n = data["row_count"]
    cells = len(ORDER_COLUMNS)
    out = pd.DataFrame()
    out["batch_date"] = data["batch_date"]
    out["row_count"] = n.astype(int)
    out["null_rate"] = (data["nulls"] / (n * cells)).round(6)
    out["dup_rate"] = (data["duplicates"].fillna(0) / n).round(6)
    out["invalid_rate"] = (data["invalid"] / (n * cells)).round(6)
    out["mean_price_usd"] = data["mean_price_usd"].fillna(0.0).round(6)
    out["mean_quantity"] = data["mean_quantity"].fillna(0.0).round(6)
    out["distinct_customer_ratio"] = (data["distinct_customers"] / n).round(6)
    out["completed_rate"] = (data["completed"] / n).round(6)
    return out[["batch_date"] + FEATURES]
