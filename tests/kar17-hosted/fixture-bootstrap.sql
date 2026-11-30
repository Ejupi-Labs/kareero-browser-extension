\set ON_ERROR_STOP on
\set kar17_app_password `cat /run/secrets/app_password`
CREATE ROLE kar17 LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'kar17_app_password';
CREATE DATABASE kar17_fixture OWNER kar17;
REVOKE CREATE, TEMPORARY ON DATABASE postgres FROM PUBLIC;
GRANT CONNECT ON DATABASE postgres TO kar17;
\unset kar17_app_password
