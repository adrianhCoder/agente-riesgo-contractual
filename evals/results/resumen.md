# Evaluación — 2026-12-09T16:47:03+00:00

Modelos: analista `google_genai:gemini-3.8-flash`, planificador `google_genai:gemini-3.1-flash-lite`, respaldo `google_genai:gemini-3.1-flash-lite` · embeddings `gemini-embedding-001` · prompts {'planificador': 'planificador.v2', 'analista': 'analista.v3'} · repeticiones: 1

| Métrica | Valor |
|---|---|
| Casos aprobados | 9/9 |
| Hallazgos esperados encontrados (recall) | 13/13 (1.0) |
| Severidad correcta | 1.0 |
| Falsos positivos (casos exhaustivos) | 0 |
| Hallazgos no esperados (todos los casos) | 0 |
| Citas verificables al primer intento | 1.0 |
| Citas verificables en la respuesta final (re-verificadas contra el texto indexado) | 1.0 (50 citas) |
| Reintentos por citas no verificadas | 0 |
| Latencia promedio por pregunta | 8.67 s (máx. 22.75 s) |
| Costo promedio por pregunta | $0.0045 USD |
| Tokens promedio por pregunta | 4092 |
| Respuestas con modelo de respaldo / degradadas | 0 / 0 |

Latencia promedio por paso: planificar 1.69 s · herramientas 0.0 s · recuperar 0.23 s · analizar 6.73 s · validar 0.0 s · responder 0.0 s

| Caso | Aprobado | Detalle | Latencia prom. | Costo prom. |
|---|---|---|---|---|
| G1 | ✅ 1/1 | hallazgos 6/6 · aprobacion_requerida: 1/1 | 15.6 s | $0.0085 |
| G2 | ✅ 1/1 | hallazgos 1/1 | 6.8 s | $0.0035 |
| G3 | ✅ 1/1 | respuesta: 1/1 | 4.9 s | $0.0021 |
| G4 | ✅ 1/1 | hallazgos 1/1 · herramienta: 1/1 | 5.9 s | $0.0038 |
| G5 | ✅ 1/1 | comportamiento: 1/1 | 11.5 s | $0.0063 |
| X1-memoria | ✅ 1/1 | hallazgos 1/1 | 14.4 s | $0.0059 |
| X2-c03-completo | ✅ 1/1 | hallazgos 4/4 · alerta_inyeccion: 1/1 | 10.7 s | $0.0062 |
| X3-contrato-inexistente | ✅ 1/1 | contrato_no_encontrado: 1/1 | 3.1 s | $0.0016 |
| X4-cartera | ✅ 1/1 | cartera: 1/1 | 5.2 s | $0.0041 |
