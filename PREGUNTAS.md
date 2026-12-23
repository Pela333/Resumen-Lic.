# Parámetros y Preferencias del Proyecto: Resumen de Licitaciones

> **Nota:** Este archivo contiene las definiciones del negocio y requerimientos del sistema. 
> Si se modifican los valores o criterios aquí listados, el sistema ajustará su comportamiento según estas pautas.

---

## 1. Perfil de la Empresa y Criterio de Selección

* **Tipo de empresa:** Constructora.
* **Alcance geográfico:** Toda la República Argentina (sin restricción provincial ni monto mínimo).
* **Especialidad principal:** Obras viales, arquitectura, infraestructura y espacio público/alumbrado.
* **Criterio de vigencia de fechas:**
  * **Solo licitaciones abiertas / vigentes:** Se descartan automáticamente llamados cuya fecha de apertura ya haya pasado (`fecha_apertura < hoy`) o figuren como adjudicadas/finalizadas, aunque el organismo las siga mostrando en su sitio.
* **Criterio de clasificación IA (`licitaciones/analizador_ia.py`):**
  * **SÍ entran:**
    - Construcción nueva, ampliaciones, remodelaciones integrales, restauraciones y puestas en valor de edificios (escuelas, hospitales, CAPS/CeSAC, universidades, oficinas públicas, galpones, etc.).
    - Obras viales (rutas, autopistas, pavimentación, bacheo vial, cordón cuneta, puentes, pasos bajo nivel, caminos rurales de envergadura).
    - Obras de infraestructura (hidráulicas, pluviales, presas, defensas, cloacas, agua potable, acueductos, eléctricas de media/alta tensión, portuarias y aeroportuarias).
    - Obras de espacio público / urbanización (plazas, parques, veredas a escala urbana, centros comerciales a cielo abierto) y obras de alumbrado público / reconversión lumínica en vía pública.
  * **Exclusiones taxativas (NO entran):**
    - Refacciones menores y mantenimiento chico puntual (pintura, puertas, arreglos chicos de cocinas o baños, contrataciones menores escolares, canchas menores / césped sintético).
    - Contrataciones de servicios, incluidas las de **servicio de obra** (mantenimiento edilicio preventivo/correctivo, limpieza y desobstrucción cloacal/pluvial, operación y mantenimiento de plantas o bombeo, corte de pasto, higiene, consultorías sin obra, seguros, vigilancia, IT/software).
    - Compras, adquisiciones o alquileres de bienes, insumos, equipamiento, máquinas viales, vehículos o materiales sueltos (aunque mencionen "para obra").
    - Circulares (con/sin consulta, aclaratorias, modificatorias), prórrogas de apertura, fe de erratas, adjudicaciones y anulaciones.
  * **Portales y boletines:** Se monitorean los 34 portales y boletines oficiales (Nación, CABA, PBA y municipios) aplicando este filtrado tanto en origen como de manera centralizada.
  * **Filtro de montos mínimos:** Configurable en `config.toml` (`[filtros].presupuesto_minimo_pesos`). Permite establecer un umbral de presupuesto oficial mínimo para descartar obras pequeñas.
  * Catálogo completo de enlaces y estado de desarrollo: ver archivo [FUENTES.md](FUENTES.md).

---

## 2. Campos Requeridos en el Resumen (PDF y Mail)

Para cada licitación detectada, el sistema intentará recopilar los siguientes datos:

1. **Organismo Emisor** (Ej.: Dirección de Vialidad PBA, AUBASA, etc.)
2. **Número de Licitación / Expediente**
3. **Objeto / Descripción de la Obra**
4. **Presupuesto Oficial** (Monto en ARS o USD)
5. **Fecha y Hora Límite de Presentación de Ofertas**
6. **Fecha, Hora y Lugar del Acto de Apertura de Sobres**
7. **Valor del Pliego** (Monto o si es "Sin Costo")
8. **Enlace Directo** a la publicación oficial / pliego digital

---

## 3. Alcance de la Extracción

* **Fase Actual (IA Estructurada - $0.00):** Cada candidato vigente entrega su texto íntegro a **Google Gemini (`gemini-3.5-flash`)** vía `GEMINI_API_KEY` gratuita para clasificar la obra con precisión contextual y extraer limpiamente organismo, objeto, código de proceso, presupuesto oficial (separado del valor del pliego) y fecha de apertura, con caché en SQLite e identidad canónica anti-duplicados.
* **Fase Futura (Escalamiento):** Descarga automática de pliegos adjuntos (archivos PDF) y lectura profunda mediante OCR / IA para buscar presupuestos o plazos que no figuren en la carátula web.

---

## 4. Destinatarios y Canales de Envío

* **Destinatario Principal:** Usuario (correo personal / cuenta designada).
* **Canal Principal:** Correo electrónico con:
  * Cuerpo del mail en HTML visual y ejecutivo (lectura rápida en smartphone).
  * Archivo PDF adjunto con el detalle consolidado listo para archivar/imprimir.
* **Alertas por Montos Extraordinarios / Canales Secundarios:** Desactivadas por el momento. (Preparado para incorporar Telegram / WhatsApp y alertas de presupuestos altos a futuro).

---

## 5. Frecuencia y Horario de Envío

* **Días de Envío:** Lunes a Viernes (todos los días hábiles, excepto sábados y domingos).
* **Horario de Entrega:** 8:00 AM (Hora Oficial de la República Argentina, UTC-3).
* **Criterio de Novedades:** Control de duplicados por identificador único (ID/Expediente). Se reporta todo lo nuevo publicado desde el último envío exitoso.

---

## 6. Estado de Presupuesto y Roadmap Tecnológico

* **Presupuesto Actual:** **$0.00 USD**.
* **Arquitectura de Fase 1 (Costo Cero):**
  * Extracción: Python con librerías estándar / de código abierto.
  * Clasificación / Ordenamiento IA: Capa gratuita de Google AI Studio (Gemini Flash). Límites de uso gratuito **a verificar** en la página oficial antes de usarla; todavía no hace falta para el piloto.
  * Ejecución programada: Tarea programada local (Windows Task Scheduler) o GitHub Actions Free.
  * Envío de mail: Servidor SMTP gratuito (cuenta de Gmail dedicada con contraseña de aplicación).
* **Arquitectura de Fase 2 (A financiar tras validación exitosa):**
  * Migración a servidor VPS propio en Argentina/Latinoamérica (para evitar bloqueos de IP).
  * Conexión a APIs pagas de IA (Anthropic Claude / OpenAI / Gemini Paid) para procesar pliegos PDF pesados.
  * Incorporación de proxies residenciales en caso de portales con bloqueos anti-bot avanzados.
  * Suma de más fuentes provinciales, nacionales (Compr.AR, Contrat.AR) y municipales.

---

## 7. Decisiones del Usuario y Configuración

1. **Filtro de obras vs. compras y servicios:**
   * **Criterio estricto:** Solo se incluyen **obras** (arquitectura, viales, hidráulicas, sanitarias, eléctricas de envergadura, etc.).
   * Se descartan compras de insumos, servicios de mantenimiento de equipamiento puntual, software/nube y equipamiento naval.
   * Filtro de monto mínimo configurable en `config.toml` (`presupuesto_minimo_pesos`).
2. **Cuenta de envío:**
   * Configurada cuenta Gmail dedicada: `ignaciobordoli44@gmail.com` con contraseña de aplicación de 16 caracteres. Destinatarios: `ignaciobordoli44@gmail.com` y `gremiro.pf@gmail.com`.

3. **Entorno de ejecución programada:**
   * **GitHub Actions** (programado para lunes, miércoles y viernes a las 8:00 AM hora argentina / 11:00 UTC).
   * Persistencia de base de datos (`licitaciones.db`) mediante guardado automático en el repositorio para no repetir envíos entre ejecuciones en la nube.

