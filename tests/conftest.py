import duckdb
import pytest

from scd2s.config import TableContract

CONTRACT = TableContract(
    table="dim_customers", natural_key="customer_id",
    valid_from="valid_from", valid_to="valid_to", is_current="is_current",
)


@pytest.fixture()
def con():
    c = duckdb.connect()
    c.execute(
        "CREATE TABLE dim_customers (customer_id INTEGER, attr VARCHAR,"
        " valid_from TIMESTAMP, valid_to TIMESTAMP, is_current BOOLEAN)"
    )
    return c


def insert(con, rows):
    con.executemany("INSERT INTO dim_customers VALUES (?, ?, ?, ?, ?)", rows)
