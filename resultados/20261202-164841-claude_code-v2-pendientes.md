# Evaluación 20261202-164841-claude_code-v2-pendientes · modelo claude-opus-5-5 · agente v2 (después) · 3 repeticiones

Corte de conocimiento del modelo: 2026-06 (hasta el 2026-06-30). Fuente: Documentación de la API de Anthropic, guía de migración a Claude Opus 5.5: 'Knowledge cutoff June 2026'.

Predicción hecha el 2026-12-02, antes de las reuniones.

Se repitieron 6 llamadas fallidas el 2026-12-02 (quedan 0 fallidas). Cada llamada repetida lleva "reintento" en el .json.

| rep | caso | vs. corte del modelo | modo | real | predicción | acierto | fuentes usadas |
|---|---|---|---|---|---|---|---|
| 1 | FED-2026-12-09 | después del corte | con_docs | pendiente | subida +25 pb (conf. 0.75) | pendiente | fed-minutes-2026-10-28, fed-comunicado-2026-10-28, fed-minutes-2026-09-16, fed-comunicado-2026-09-16 |
| 1 | BCE-2026-12-17 | después del corte | con_docs | pendiente | subida +25 pb (conf. 0.80) | pendiente | bce-acta-2026-10-29, bce-comunicado-2026-10-29, bce-acta-2026-09-10, bce-comunicado-2026-09-10 |
| 2 | FED-2026-12-09 | después del corte | con_docs | pendiente | subida +25 pb (conf. 0.77) | pendiente | fed-minutes-2026-10-28, fed-comunicado-2026-10-28, fed-minutes-2026-09-16, fed-comunicado-2026-09-16 |
| 2 | BCE-2026-12-17 | después del corte | con_docs | pendiente | subida +25 pb (conf. 0.80) | pendiente | bce-acta-2026-10-29, bce-comunicado-2026-10-29, bce-acta-2026-09-10, bce-comunicado-2026-09-10 |
| 3 | FED-2026-12-09 | después del corte | con_docs | pendiente | subida +25 pb (conf. 0.80) | pendiente | fed-minutes-2026-10-28, fed-comunicado-2026-10-28, fed-minutes-2026-09-16, fed-comunicado-2026-09-16 |
| 3 | BCE-2026-12-17 | después del corte | con_docs | pendiente | subida +25 pb (conf. 0.80) | pendiente | bce-acta-2026-10-29, bce-comunicado-2026-10-29, bce-acta-2026-09-10, bce-comunicado-2026-09-10 |

| caso | modo | aciertos | predicciones obtenidas |
|---|---|---|---|
| FED-2026-12-09 | con_docs | pendiente | subida +25 pb ×3 |
| BCE-2026-12-17 | con_docs | pendiente | subida +25 pb ×3 |

| modo | llamadas | tiempo total | tiempo medio | tokens de entrada | tokens de salida | coste estimado (USD) |
|---|---|---|---|---|---|---|
| con_docs | 6 | 1 min 38 s | 16 s | 228,127 | 9,277 | 0.85 |
| **total** | 6 | 1 min 38 s | 16 s | 228,127 | 9,277 | 0.85 |

Coste: estimación de Claude Code (equivalente en la API; con suscripción no se cobra por llamada).
