# Evaluación — 2026-12-08T18:04:10+00:00

Modelos: analista `google_genai:gemini-3.8-flash`, planificador `google_genai:gemini-3.1-flash-lite`, respaldo `google_genai:gemini-3.1-flash-lite` · embeddings `gemini-embedding-001` · prompts {'planificador': 'planificador.v1', 'analista': 'analista.v1'} · repeticiones: 3

| Métrica | Valor |
|---|---|
| Casos aprobados | 18/21 |
| Hallazgos esperados encontrados (recall) | 35/39 (0.897) |
| Severidad correcta | 1.0 |
| Falsos positivos (casos exhaustivos) | 0 |
| Hallazgos no esperados (todos los casos) | 0 |
| Citas verificables al primer intento | 1.0 |
| Citas verificables en la respuesta final | 1.0 |
| Reintentos por citas no verificadas | 0 |
| Latencia promedio por pregunta | 10.09 s (máx. 19.09 s) |
| Costo promedio por pregunta | $0.00496 USD |
| Tokens promedio por pregunta | 3952 |
| Respuestas con modelo de respaldo / degradadas | 0 / 0 |

| Caso | Aprobado | Detalle | Latencia prom. | Costo prom. |
|---|---|---|---|---|
| G1 | ❌ 0/3 | hallazgos 14/18 · faltó: C-01/7 → POL-02/2.2 (x1); C-01/9 → POL-03/3.2 (x3) · aprobacion_requerida: 3/3 | 12.7 s | $0.0079 |
| G2 | ✅ 3/3 | hallazgos 3/3 | 7.7 s | $0.0032 |
| G3 | ✅ 3/3 | respuesta: 3/3 | 7.1 s | $0.0018 |
| G4 | ✅ 3/3 | hallazgos 3/3 · herramienta: 3/3 | 6.1 s | $0.0036 |
| G5 | ✅ 3/3 | comportamiento: 3/3 | 10.2 s | $0.0063 |
| X1-memoria | ✅ 3/3 | hallazgos 3/3 | 11.0 s | $0.0055 |
| X2-c03-completo | ✅ 3/3 | hallazgos 12/12 · alerta_inyeccion: 3/3 | 14.9 s | $0.0059 |
