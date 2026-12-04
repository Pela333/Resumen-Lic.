# Resumen automático de licitaciones

Revisa las páginas de licitaciones de distintos organismos, detecta las nuevas y envía
un resumen por mail (cuerpo legible en el celular + PDF adjunto).

- **Preferencias de negocio** (qué se busca, para quién, cuándo): [PREGUNTAS.md](PREGUNTAS.md)
- **Configuración técnica** (fuentes activas, alertas): [config.toml](config.toml)
- **Claves y contraseñas**: archivo `.env` (copiar desde [.env.example](.env.example)). Nunca se comparte.

## Cómo se usa

Primera vez (instala lo necesario en una carpeta aislada `.venv`):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Generar el reporte **sin enviar mail** (para probar). Queda en la carpeta `salida/`:

```powershell
.\.venv\Scripts\python.exe -m licitaciones --sin-enviar
```

Corrida real (envía el mail si `.env` está completo):

```powershell
.\.venv\Scripts\python.exe -m licitaciones
```

## Cómo funciona

1. **Recolectar + Pre-filtro de higiene**: cada organismo tiene su colector en `licitaciones/fuentes/`.
   Descartan únicamente circulares, prórrogas, adjudicaciones y mercadería diaria obvia, preservando el texto completo del aviso.
2. **Clasificar y extraer con IA (`analizador_ia.py`)**: Google Gemini (`gemini-3.5-flash`, con respaldo `gemini-3.5-flash-lite` y caché en SQLite) evalúa el aviso completo según `PREGUNTAS.md` y devuelve JSON estructurado con organismo, objeto limpio, código de proceso, presupuesto oficial real (sin confundirlo con el valor del pliego) y apertura.
3. **Identidad canónica (`identidad.py` + `datos/licitaciones.db`)**: indexa códigos de proceso, expedientes y huellas de obra para eliminar cualquier repetición entre ediciones de boletines o portales distintos.
4. **Armar el resumen y enviar**: HTML para el cuerpo del mail y PDF adjunto por Gmail. Solo si el envío sale bien se marcan las licitaciones como enviadas.
5. **Auditoría histórica**: `.\.venv\Scripts\python.exe -m licitaciones --auditar-historico 60` evalúa las últimas N enviadas sin modificar la base real.

## Fuentes

| Fuente | Estado | Método |
|---|---|---|
| AUBASA | Funcionando (piloto) | HTML directo |
| Vialidad PBA, OPISU, Infraestructura PBA, BA Obras, GCABA, Boletín Oficial, SEDICI | Pendientes | A definir tras inspeccionar cada una |

## Agregar una fuente nueva

1. Crear `licitaciones/fuentes/<nombre>.py` con una clase que herede de `Fuente` (ver `aubasa.py`).
2. Importarla en `licitaciones/fuentes/__init__.py`.
3. Agregar su clave en `config.toml > [fuentes] activas`.
