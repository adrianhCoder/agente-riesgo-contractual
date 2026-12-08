# Evaluación — 2026-12-08T18:08:18+00:00

Modelos: analista `google_genai:gemini-3.8-flash`, planificador `google_genai:gemini-3.1-flash-lite`, respaldo `google_genai:gemini-3.1-flash-lite` · embeddings `gemini-embedding-001` · prompts {'planificador': 'planificador.v1', 'analista': 'analista.v2'} · repeticiones: 3

| Métrica | Valor |
|---|---|
| Casos aprobados | 21/21 |
| Hallazgos esperados encontrados (recall) | 39/39 (1.0) |
| Severidad correcta | 1.0 |
| Falsos positivos (casos exhaustivos) | 0 |
| Hallazgos no esperados (todos los casos) | 0 |
| Citas verificables al primer intento | 1.0 |
| Citas verificables en la respuesta final | 1.0 |
| Reintentos por citas no verificadas | 0 |
| Latencia promedio por pregunta | 10.17 s (máx. 17.71 s) |
| Costo promedio por pregunta | $0.00512 USD |
| Tokens promedio por pregunta | 4087 |
| Respuestas con modelo de respaldo / degradadas | 0 / 0 |

| Caso | Aprobado | Detalle | Latencia prom. | Costo prom. |
|---|---|---|---|---|
| G1 | ✅ 3/3 | hallazgos 18/18 · aprobacion_requerida: 3/3 | 16.4 s | $0.0085 |
| G2 | ✅ 3/3 | hallazgos 3/3 | 5.7 s | $0.0033 |
| G3 | ✅ 3/3 | respuesta: 3/3 | 5.3 s | $0.0019 |
| G4 | ✅ 3/3 | hallazgos 3/3 · herramienta: 3/3 | 8.5 s | $0.0036 |
| G5 | ✅ 3/3 | comportamiento: 3/3 | 10.3 s | $0.0061 |
| X1-memoria | ✅ 3/3 | hallazgos 3/3 | 10.8 s | $0.0058 |
| X2-c03-completo | ✅ 3/3 | hallazgos 12/12 · alerta_inyeccion: 3/3 | 13.4 s | $0.0061 |
