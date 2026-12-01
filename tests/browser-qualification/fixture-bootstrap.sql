\set ON_ERROR_STOP on
\set fixture_app_password `cat /run/secrets/app_password`
CREATE ROLE listing_fixture_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'fixture_app_password';
CREATE DATABASE listing_fixture OWNER listing_fixture_app;
REVOKE CREATE, TEMPORARY ON DATABASE postgres FROM PUBLIC;
GRANT CONNECT ON DATABASE postgres TO listing_fixture_app;
\unset fixture_app_password
