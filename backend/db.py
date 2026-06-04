from __future__ import annotations

import pymysql
import pymysql.cursors

from backend.settings import get_mysql_config


def get_connection():
    mysql = get_mysql_config()
    return pymysql.connect(
        host=mysql["host"],
        port=int(mysql.get("port", 3306)),
        user=mysql["user"],
        password=mysql["password"],
        database=mysql["database"],
        charset=mysql.get("charset", "utf8mb4"),
        cursorclass=pymysql.cursors.DictCursor,
    )
