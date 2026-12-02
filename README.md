# Predicción de decisiones de tipos (Fed y BCE)

Sistema que predice decisiones de tipos de la Fed y del BCE usando solo
documentos oficiales publicados antes de cada reunión. El agente (`agente.py`)
es un script aparte: no tiene búsqueda web y solo recibe documentos filtrados
por fecha. Estado actual: versión básica («antes»), sin mejoras.

Informe de resultados: doc «Predicción de tipos Fed/BCE: versión «antes»» en claude.ai.

## Archivos

| Archivo | Qué es |
| --- | --- |
| `casos.json` | Reuniones evaluadas, su decisión real (verificada en el comunicado oficial) y la fecha de corte de cada modelo. El agente nunca lo lee. |
| `fuentes.json` | Catálogo de documentos oficiales con su fecha de publicación. Regla: comunicado y acta de la reunión anterior a cada caso. |
| `docs/` | Texto de esos documentos, descargado con `descargar_docs.py`. |
| `agente.py` | Agente: una llamada al modelo, sin herramientas, solo con documentos de fecha anterior a la reunión. |
| `evaluar.py` | Ejecuta el agente en todos los casos y modos y genera la tabla. |
| `resultados/` | Tablas (`.md`) y detalle (`.json`) de cada evaluación. |

## Puesta en marcha en un ordenador nuevo (Windows)

1. Instala Python 3.11 o posterior y Git.
2. Clona el repositorio y entra en la carpeta.
3. Instala las dependencias:

   ```powershell
   python -m pip install -r requirements.txt
   ```

4. Elige un proveedor (ver abajo) y lanza la evaluación:

   ```powershell
   python evaluar.py --proveedor claude_code
   ```

`docs/` ya está en el repositorio, así que no hace falta volver a descargar
nada. Para regenerarlo: `python descargar_docs.py --forzar`.

## Proveedores

| Proveedor | Cómo se autentica | Notas |
| --- | --- | --- |
| `claude_code` | Suscripción de Claude: instala Claude Code (`irm https://claude.ai/install.ps1 \| iex`) e inicia sesión una vez con `claude`. | El usado en los resultados actuales. Comprueba el aislamiento con `python agente.py --comprobar-claude-code`: debe decir «OK: sin herramientas». |
| `claude` | `$env:ANTHROPIC_API_KEY = "..."` en la terminal. | La clave necesita crédito y estar asignada a un workspace. |
| `groq` | `$env:GROQ_API_KEY = "..."` en la terminal. | Modelo `openai/gpt-oss-120b`. El plan gratuito (8.000 tokens/minuto) no admite el modo con documentos. |

Las claves se ponen solo en la terminal; no se guardan en ningún archivo del
repositorio.

Si Windows no encuentra `claude` tras instalarlo, añade su carpeta al PATH:
`$env:Path += ";$env:USERPROFILE\.local\bin"`.

## Opciones de evaluación

```powershell
python evaluar.py --proveedor claude_code                         # los tres modos, versión v1
python evaluar.py --proveedor claude_code --modos con_docs        # solo un modo
python evaluar.py --proveedor groq --casos BCE-2026-09-10         # un caso

# Evaluación estándar: casos posteriores al corte, con documentos, 3 repeticiones
python evaluar.py --proveedor claude_code --version v2 --modos con_docs --periodo despues --repeticiones 3

# Predecir las reuniones aún sin decidir ("real": null en casos.json)
python evaluar.py --proveedor claude_code --version v2 --modos con_docs --pendientes --repeticiones 3

# Repetir solo las llamadas que fallaron (p. ej. por el límite de uso)
python evaluar.py --reintentar-fallos resultados/<archivo>.json
```

Modos: `con_docs` (con los documentos filtrados), `sin_docs` (mismo prompt sin
documentos) y `memoria` (pregunta directa: ¿recuerda la decisión?). La tabla
marca si cada reunión es anterior o posterior al corte del modelo, y añade la
puntuación de Brier y el tiempo, los tokens y el coste de cada modo.

Versiones del agente:

- `v1` («antes»): prompt genérico y todos los documentos anteriores del banco.
- `v2` («después»): análisis guiado en cinco pasos, probabilidad de cada opción
  y solo documentos recientes (como máximo 4, de los últimos 120 días).

Cuando se conozca una decisión pendiente, se anota en `casos.json` (campo
`real`) y se vuelve a ejecutar la evaluación sin `--pendientes`.
