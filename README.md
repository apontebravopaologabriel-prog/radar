# Radar

Encuentra ofertas de trabajo en Perú, compara lo que piden las empresas y lleva tus postulaciones en un solo lugar. Radar funciona en tu equipo, sin cuenta de Radar, sin CV obligatorio y sin necesidad de contratar una IA.

**[Instalar](#instalar) · [Primeros pasos](#primeros-pasos) · [Actualizar ofertas](#actualizar-ofertas) · [Privacidad](#privacidad)**

![Mapa de ofertas por distrito y bandeja de resultados](docs/screenshots/map.webp)

*Todas las imágenes usan empresas, ofertas y procesos ficticios. Las ubicaciones son aproximadas.*

## Instalar

**No necesitas instalar Chromium ni un servidor de base de datos.** Radar crea su propio archivo SQLite local. El instalador de Windows incluye Python y la interfaz ya compilada. Desde el código, SQLite viene con la distribución oficial de Python.

### Windows 10 y 11 · 64 bits (x64)

1. Busca **1.1.0 o posterior** en [Releases](https://github.com/apontebravopaologabriel-prog/radar/releases). **Si solo ves 1.0.2**, usa la opción desde el código de abajo para obtener la nueva interfaz.
2. Descarga `Radar-Setup-<versión>.exe` y `SHA256SUMS.txt`. En PowerShell, desde Descargas, ejecuta `Get-FileHash .\Radar-Setup-1.1.0.exe -Algorithm SHA256` (ajusta la versión). Compara el resultado. El instalador no está firmado: si no puedes verificar el origen o la suma no coincide, no lo ejecutes.
3. Abre el instalador y luego **Radar** desde Inicio. La ventana usa [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/), habitual en Windows 11 y muchos equipos Windows 10. Si la ventana no arranca, Radar intenta abrir el navegador predeterminado.

### macOS, Linux y Windows desde el código

1. Instala [Python 3.12](https://www.python.org/downloads/) y [Node.js 22 con npm](https://nodejs.org/en/download). No hace falta Git. En macOS se usa el navegador predeterminado; no hay un `.dmg` publicado.
2. Descarga **Code → Download ZIP**, descomprime el archivo y abre Terminal o PowerShell en la carpeta que contiene `instalar.py`. Usa una carpeta donde puedas escribir.
3. Ejecuta el comando correspondiente. La primera vez necesita internet para preparar `.venv` y compilar la interfaz. Al terminar, abre Radar.

| Sistema | Instalar y abrir | Volver a abrir desde esa carpeta |
| --- | --- | --- |
| macOS o Linux | `python3 instalar.py` | `.venv/bin/radar-app` |
| Windows (PowerShell) | `py -3.12 instalar.py` | `.\.venv\Scripts\radar-app.exe` |

Si se abre el navegador, deja la terminal abierta. Puedes entrar en [Radar local](http://127.0.0.1:8100/radar) y detener el servidor con `Ctrl+C`. Chromium solo es necesario para el lanzador opcional de escritorio de Linux. [Instalación manual](docs/operations.md#install) · [Añadir Indeed y LinkedIn en macOS o Linux](docs/operations.md#ingestion)

## Primeros pasos

1. Elige **Ingeniería Industrial**, **Ingeniería de Sistemas y Software**, **Economía y Finanzas** o **Minería y Energía**. Puedes añadir otra carrera desde Ajustes → Búsqueda.
2. Pulsa **Comenzar a buscar ofertas**. Radar consulta portales públicos; puedes seguir explorando mientras trabaja. Si eliges **Explorar sin buscar ahora**, no se inicia esa búsqueda manual.
3. Elige **Ver guía rápida** u **Omitir tutorial**. Puedes repetir los cinco pasos en **Ajustes → Guía rápida**.
4. Abre una oferta y revisa su descripción. Si quieres comparar los requisitos con tu experiencia, importa un PDF con texto o un DOCX en **Ajustes → Mi CV**. Revisa los datos antes de guardarlos.

<details>
<summary>Ver la bienvenida</summary>

![Elegir un mercado sin tener que cargar un CV](docs/screenshots/welcome.webp)

</details>

## Qué puedes hacer

- **Mapa:** explora Lima y Callao por distrito, Perú por departamento o puestos remotos en Mundo. Radar muestra ofertas en un radio aproximado de 2, 5 o 10 km.
- **Filtros:** busca por cargo, empresa, área, fecha o modalidad. En **Más filtros** puedes elegir experiencia, formación, competencia, sueldo, jornada, contrato y portal. La búsqueda de la bandeja solo filtra esa lista.
- **Ofertas:** ★ guarda una oportunidad; el ojo la oculta; **✓ Postulé** registra un envío que ya hiciste y lo mueve a Mi búsqueda. No envía una solicitud.
- **Análisis:** compara periodos, sueldos y competencias. Pulsa una barra o cruza área y herramienta en la matriz para filtrar el panel. Abre con 30 días e incluye ofertas cerradas. Desde **Filtros** puedes importar los criterios del mapa sin cambiar tu búsqueda. En **Distribución salarial** elige la moneda y el periodo que quieres ver. Las cifras describen la muestra capturada, no todo el mercado.
- **Mi búsqueda:** cambia la etapa desde cada fila y usa **Editar proceso** para añadir fecha, hora, contacto, enlace y notas. Archivar no equivale a recibir un rechazo.
- **Favoritos → Auto-postular** es una integración opcional con un ejecutor externo (`worker-assistant`, no incluido). Radar y su servidor MCP funcionan sin él. El MCP no envía postulaciones. **Revisar lote** solo lista ofertas locales. **Confirmar y enviar** postula a los IDs mostrados; si cambia la disponibilidad, vuelve a revisar el lote.

| Análisis | Mi búsqueda |
| --- | --- |
| ![Competencias y salarios de ejemplo](docs/screenshots/analysis.webp) | ![Procesos y postulaciones ficticios](docs/screenshots/tracking.webp) |

## Actualizar ofertas

Pulsa el icono de radar (**Actualizar ofertas**) a la izquierda, encima de Ajustes, o ve a **Ajustes → Actualizaciones**. Elige el mercado y el tipo de búsqueda y pulsa **Actualizar ahora**. No necesitas el agente.

| Opción | Cuándo usarla |
| --- | --- |
| Normal | Para empezar o actualizar el mercado habitual. |
| Solo novedades | Para buscar publicaciones de los últimos dos días. |
| Exhaustiva · todo Perú | Para ampliar la cobertura nacional. Puede tardar varias horas. |
| Opciones avanzadas | Para explorar distritos de Lima y Callao, departamentos o trabajo remoto internacional. |

Cerrar el cuadro de progreso no detiene la búsqueda. Mantén Radar abierto. Si algún portal falla, revisa **Búsquedas por portal**. Una muestra parcial no significa que no haya ofertas. El mapa muestra inicialmente los últimos siete días. La actualización manual no cambia la frecuencia automática.

## Configurar Radar

- **Ajustes → Actualizaciones:** elige entre 1 y 30 días o **Desactivada · solo manual** y pulsa **Guardar frecuencia**. El valor inicial es semanal. En Windows y macOS, deja Radar en ejecución; si la actualización vence mientras está cerrado, se comprueba al volver a abrir. En Linux puede encargarse el temporizador de usuario de systemd.
- **Ajustes → Clientes MCP:** elige Claude Desktop, Cursor o Gemini CLI y copia la configuración o confirma la instalación. Para Claude Code copia el comando; para otros clientes usa la configuración manual. Reinicia el cliente y pídele ejecutar `health` de Radar. [Permisos y privacidad de MCP](docs/mcp.md).
- **Ajustes → Datos:** crea un respaldo de la base antes de actualizar. Los archivos del CV y las claves se respaldan por separado.

## Privacidad

El CV, las ofertas y el seguimiento se guardan localmente. No compartas tu carpeta de datos, archivos `.env` ni capturas con datos personales. Mantén la API en `127.0.0.1`. Radar necesita internet para consultar portales y el mapa en línea. Si activas una IA externa, el proveedor puede recibir contexto del perfil y de las ofertas. [Conexiones externas](docs/data-sources.md) · [Seguridad](docs/security.md) · [Respaldos](docs/operations.md#what-to-back-up-and-where).

## Más información

[Solución de problemas](docs/troubleshooting.md) · [Mi CV](docs/cv.md) · [Carreras](docs/careers.md) · [Agente](docs/agent.md) · [MCP](docs/mcp.md) · [Arquitectura](docs/architecture.md) · [SQLite](docs/database.md) · [Contribuir](AGENTS.md) · [Empaquetado](docs/packaging.md)

[Licencia MIT](LICENSE). Proyecto independiente, sin afiliación a los portales. Respeta sus términos, límites de acceso y `robots.txt`. Radar no evita controles de acceso ni utiliza IA para decidir la validez de un anuncio o asignar puntajes de encaje.
