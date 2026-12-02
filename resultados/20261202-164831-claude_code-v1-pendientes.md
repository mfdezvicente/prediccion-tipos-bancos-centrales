# Evaluación 20261202-164831-claude_code-v1-pendientes · modelo claude-opus-5-5 · agente v1 (antes) · 3 repeticiones

Corte de conocimiento del modelo: 2026-06 (hasta el 2026-06-30). Fuente: Documentación de la API de Anthropic, guía de migración a Claude Opus 5.5: 'Knowledge cutoff June 2026'.

Predicción hecha el 2026-12-02, antes de las reuniones.

Se repitieron 4 llamadas fallidas el 2026-12-02 (quedan 0 fallidas). Cada llamada repetida lleva "reintento" en el .json.

| rep | caso | vs. corte del modelo | modo | real | predicción | acierto | fuentes usadas |
|---|---|---|---|---|---|---|---|
| 1 | FED-2026-12-09 | después del corte | con_docs | pendiente | subida +25 pb (conf. 0.75) | pendiente | fed-comunicado-2026-10-28, fed-minutes-2026-10-28, fed-comunicado-2026-09-16, fed-minutes-2026-09-16, fed-minutes-2026-07-29 |
| 1 | BCE-2026-12-17 | después del corte | con_docs | pendiente | subida +25 pb (conf. 0.80) | pendiente | bce-acta-2026-10-29, bce-comunicado-2026-10-29, bce-acta-2026-09-10, bce-comunicado-2026-09-10, bce-acta-2026-07-23, bce-comunicado-2026-07-23, bce-acta-2026-06-11, bce-comunicado-2026-06-11 |
| 2 | FED-2026-12-09 | después del corte | con_docs | pendiente | subida +25 pb (conf. 0.72) | pendiente | fed-minutes-2026-10-28, fed-comunicado-2026-10-28, fed-minutes-2026-09-16, fed-comunicado-2026-09-16, fed-minutes-2026-07-29 |
| 2 | BCE-2026-12-17 | después del corte | con_docs | pendiente | subida +25 pb (conf. 0.80) | pendiente | bce-acta-2026-10-29, bce-comunicado-2026-10-29, bce-acta-2026-09-10, bce-comunicado-2026-09-10, bce-acta-2026-07-23, bce-acta-2026-06-11 |
| 3 | FED-2026-12-09 | después del corte | con_docs | pendiente | subida +25 pb (conf. 0.75) | pendiente | fed-minutes-2026-10-28, fed-comunicado-2026-10-28, fed-minutes-2026-09-16, fed-comunicado-2026-09-16, fed-minutes-2026-07-29 |
| 3 | BCE-2026-12-17 | después del corte | con_docs | pendiente | subida +25 pb (conf. 0.78) | pendiente | bce-acta-2026-10-29, bce-comunicado-2026-10-29, bce-acta-2026-09-10, bce-comunicado-2026-09-10, bce-acta-2026-07-23, bce-acta-2026-06-11 |

| caso | modo | aciertos | predicciones obtenidas |
|---|---|---|---|
| FED-2026-12-09 | con_docs | pendiente | subida +25 pb ×3 |
| BCE-2026-12-17 | con_docs | pendiente | subida +25 pb ×3 |

| modo | llamadas | tiempo total | tiempo medio | tokens de entrada | tokens de salida | coste estimado (USD) |
|---|---|---|---|---|---|---|
| con_docs | 6 | 1 min 11 s | 12 s | 690,775 | 6,384 | 4.11 |
| **total** | 6 | 1 min 11 s | 12 s | 690,775 | 6,384 | 4.11 |

Coste: estimación de Claude Code (equivalente en la API; con suscripción no se cobra por llamada).
