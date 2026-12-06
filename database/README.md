# MySQL 8.0+ & MySQL Workbench Management Guide

1. **Execute Initial Schema in MySQL Workbench**
   - Open **MySQL Workbench** and connect to your local MySQL 8.0+ server (`127.0.0.1:3306`).
   - Open [`01_create_schema.sql`](01_create_schema.sql) (`File -> Open SQL Script...`) and run it (`Cmd+Shift+Enter`).
   - Optionally open [`02_spatial_queries_and_views.sql`](02_spatial_queries_and_views.sql) to create views and inspect spatial queries.

2. **Configure `.env`**
   ```env
   MYSQL_HOST=127.0.0.1
   MYSQL_PORT=3306
   MYSQL_USER=root
   MYSQL_PASSWORD=<your_mysql_password>
   MYSQL_DATABASE=geospatial_intelligence
   ```

3. **Alembic Database Migrations**
   ```bash
   cd backend
   source .venv/bin/activate
   alembic upgrade head
   ```
   Alembic manages schema migrations while staying 100% compatible with tables created by `01_create_schema.sql`.
