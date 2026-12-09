# Evaluación — 2026-12-09T03:50:33+00:00

Modelos: analista `google_genai:gemini-3.8-flash`, planificador `google_genai:gemini-3.1-flash-lite`, respaldo `google_genai:gemini-3.1-flash-lite` · embeddings `gemini-embedding-001` · prompts {'planificador': 'planificador.v2', 'analista': 'analista.v3'} · repeticiones: 1

| Métrica | Valor |
|---|---|
| Casos aprobados | 9/9 |
| Hallazgos esperados encontrados (recall) | 13/13 (1.0) |
| Severidad correcta | 1.0 |
| Falsos positivos (casos exhaustivos) | 0 |
| Hallazgos no esperados (todos los casos) | 0 |
| Citas verificables al primer intento | 1.0 |
| Citas verificables en la respuesta final | 1.0 |
| Reintentos por citas no verificadas | 0 |
| Latencia promedio por pregunta | 7.35 s (máx. 14.14 s) |
| Costo promedio por pregunta | $0.00455 USD |
| Tokens promedio por pregunta | 4106 |
| Respuestas con modelo de respaldo / degradadas | 0 / 0 |

| Caso | Aprobado | Detalle | Latencia prom. | Costo prom. |
|---|---|---|---|---|
| G1 | ✅ 1/1 | hallazgos 6/6 · aprobacion_requerida: 1/1 | 14.0 s | $0.0088 |
| G2 | ✅ 1/1 | hallazgos 1/1 | 5.6 s | $0.0035 |
| G3 | ✅ 1/1 | respuesta: 1/1 | 4.3 s | $0.0021 |
| G4 | ✅ 1/1 | hallazgos 1/1 · herramienta: 1/1 | 6.4 s | $0.0038 |
| G5 | ✅ 1/1 | comportamiento: 1/1 | 9.2 s | $0.0060 |
| X1-memoria | ✅ 1/1 | hallazgos 1/1 | 10.0 s | $0.0060 |
| X2-c03-completo | ✅ 1/1 | hallazgos 4/4 · alerta_inyeccion: 1/1 | 11.1 s | $0.0065 |
| X3-contrato-inexistente | ✅ 1/1 | contrato_no_encontrado: 1/1 | 2.6 s | $0.0016 |
| X4-cartera | ✅ 1/1 | cartera: 1/1 | 5.1 s | $0.0042 |
