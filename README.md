# Radar

Encuentra ofertas de trabajo en Perú, compara lo que piden las empresas y lleva tus postulaciones en un solo lugar. Radar funciona en tu equipo, sin cuenta de Radar, sin CV obligatorio y sin necesidad de contratar una IA.

**[Instalar](#instalar) · [Primeros pasos](#primeros-pasos) · [Actualizar ofertas](#actualizar-ofertas) · [Privacidad](#privacidad)**

![Mapa de ofertas por distrito y bandeja de resultados](docs/screenshots/map.webp)

*Todas las imágenes usan empresas, ofertas y procesos ficticios. Las ubicaciones son aproximadas.*

## Instalar

### Windows de 64 bits

En la sección **Releases** de este repositorio, busca la versión **1.1.0 o posterior** y descarga `Radar-Setup-<versión>.exe` y `SHA256SUMS.txt`. Compara el SHA-256 del instalador con el publicado antes de abrirlo. El instalador no tiene firma digital. Si no puedes verificar su procedencia, no lo ejecutes.

**Si solo ves v1.0.2**, esa versión todavía no incluye este inicio guiado. Usa el código de esta rama siguiendo la [guía de instalación desde el código](docs/operations.md#install).

### Linux y macOS

Descarga **Code → Download ZIP**, descomprime el proyecto y abre una terminal en la carpeta que contiene `pyproject.toml`. Necesitas Python 3.11 o posterior, Node.js 22 y npm.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
(cd frontend && npm ci && npm run build)
radar-app
```

Las siguientes veces basta con ejecutar `.venv/bin/radar-app` desde la misma carpeta. Si prefieres usar el navegador, ejecuta `.venv/bin/radar-api` y abre [Radar local](http://127.0.0.1:8100/radar). Para añadir Indeed y LinkedIn desde el código, instala el extra `jobspy` indicado en [Operaciones](docs/operations.md#ingestion).

## Primeros pasos

1. Elige **Ingeniería Industrial** o **Ingeniería de Sistemas y Software**. Puedes añadir otra carrera desde Ajustes → Búsqueda.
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
- **Análisis:** compara sueldos publicados, competencias y experiencia. Tus acciones personales no alteran las estadísticas del mercado.
- **Mi búsqueda:** registra contactos, pruebas, entrevistas, ofertas y próximos pasos. Archivar no equivale a recibir un rechazo. **Auto-postular** es una función separada y opcional que requiere `worker-assistant` y una acción explícita; puede realizar envíos reales.

| Análisis | Mi búsqueda |
| --- | --- |
| ![Competencias y salarios de ejemplo](docs/screenshots/analysis.webp) | ![Procesos y postulaciones ficticios](docs/screenshots/tracking.webp) |

## Actualizar ofertas

Pulsa **↻** en la barra izquierda o ve a **Ajustes → Búsqueda → Actualización de ofertas**. Elige mercado y tipo de búsqueda.

| Opción | Cuándo usarla |
| --- | --- |
| Normal | Para empezar o actualizar el mercado habitual. |
| Solo novedades | Para buscar publicaciones de los últimos dos días. |
| Exhaustiva · todo Perú | Para ampliar la cobertura nacional. Puede tardar varias horas. |
| Opciones avanzadas | Para explorar distritos de Lima y Callao, departamentos o trabajo remoto internacional. |

Cerrar el cuadro de progreso no detiene la búsqueda. Mantén Radar abierto. Si algún portal falla, revisa **Búsquedas por portal**. Una muestra parcial no significa que no haya ofertas. El mapa muestra inicialmente los últimos siete días. La actualización automática es independiente de la manual y, por defecto, es semanal.

## Privacidad

El CV, las ofertas y el seguimiento se guardan localmente. No compartas tu carpeta de datos, archivos `.env` ni capturas con datos personales. Mantén la API en `127.0.0.1`. Radar necesita internet para consultar portales y el mapa en línea. Si activas una IA externa, el proveedor puede recibir contexto del perfil y de las ofertas. [Conexiones externas](docs/data-sources.md) · [Seguridad](docs/security.md) · [Respaldos](docs/operations.md#what-to-back-up-and-where).

## Más información

[Solución de problemas](docs/troubleshooting.md) · [Mi CV](docs/cv.md) · [Carreras](docs/careers.md) · [Agente](docs/agent.md) · [MCP](docs/mcp.md) · [Arquitectura](docs/architecture.md) · [SQLite](docs/database.md) · [Contribuir](AGENTS.md) · [Empaquetado](docs/packaging.md)

[Licencia MIT](LICENSE). Proyecto independiente, sin afiliación a los portales. Respeta sus términos, límites de acceso y `robots.txt`. Radar no evita controles de acceso ni utiliza IA para decidir la validez de un anuncio o asignar puntajes de encaje.
