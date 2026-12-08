-- Se ejecuta solo al crear el volumen de la base por primera vez.
CREATE EXTENSION IF NOT EXISTS vector;
-- base aparte para las pruebas de integración (make test-pg): las pruebas borran sus tablas
CREATE DATABASE riesgo_test;
\connect riesgo_test
CREATE EXTENSION IF NOT EXISTS vector;
