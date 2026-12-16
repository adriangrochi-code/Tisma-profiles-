# Laminado de referencia con los programas originales

Pedido del dueño (2026-12-16): revisar que el G-code sea igual máquina por máquina, laminando con los slicers
originales para comparar el inicio y el fin **resultantes**, y usar esos resultados para saber qué inicio usa cada
programa y cómo se pasan las imágenes a impresoras como la Prusa MINI.

`tools/slice_originals.py` lamina un cubo de 20 mm con el programa original y el perfil propio de cada impresora del
paquete, y guarda lo que el programa escribió. No usa ninguna lectura nuestra de los archivos de perfiles: la
herencia, los valores por defecto y las variables los resuelve el programa.

## Qué programa lamina cada impresora

| Impresoras del paquete | Programa | Cómo |
|---|---|---|
| De los paquetes oficiales de PrusaSlicer (`gcode.origin` = `bundle`) | PrusaSlicer 2.9.8 | Una carpeta de configuración con el paquete del fabricante instalado (y las plantillas de filamento), eligiendo impresora, impresión y filamento por nombre, como un usuario |
| De la familia OrcaSlicer leídas de su programa (`source_program`, perfiles JSON) | El ejecutable de OrcaSlicer 2.5.3 sobre la carpeta de perfiles del programa de cada impresora, en el commit de `sources.json` | `--load-settings máquina;proceso --load-filaments filamento --slice 0` |
| De Cura | No se laminan | Cura llena las variables del G-code de inicio en su programa gráfico antes de llamar a su motor; no tiene línea de comandos que lo haga |

Para un fork (Creality Print, Bambu Studio, QIDI Studio…) lo que corre es el motor de OrcaSlicer leyendo los perfiles
del fork, no el programa del fork: un perfil que no puede leer queda como «no laminada», nunca como diferencia.

Los perfiles de impresión y de filamento son los que la impresora nombra por defecto en su origen; si el programa no
los acepta, los que el paquete le da por defecto.

## Qué se compara

1. **La plantilla.** El programa escribe al final del archivo los ajustes con los que laminó, entre ellos el G-code
   de inicio y de fin tal como le quedó después de resolver la herencia (`start_gcode` / `end_gcode` en PrusaSlicer,
   `machine_start_gcode` / `machine_end_gcode` en OrcaSlicer). Tiene que ser `gcode.templates.start` / `end` del
   paquete, byte por byte.
2. **La copia convertida.** `profile.settings.machine.start_gcode` / `end_gcode` (el texto con variables simples).
   Sus líneas tienen que estar, en orden y seguidas, en lo que el programa imprimió; solo donde la copia conserva una
   variable (una temperatura que llena el filamento) la línea impresa puede diferir. Las líneas `M73` (tiempo
   restante) dependen del modelo y no se comparan. En un archivo binario PrusaSlicer quita el comentario del final de
   cada línea de comando, así que ahí se compara sin él.
3. **El resultado**, guardado como referencia: lo que tiene que dar el motor al laminar el mismo cubo con los mismos
   perfiles.

## La referencia (`reference/sliced/<fabricante>.json`)

`{"model": "20 mm cube", "printers": {"<archivo del modelo>#<variante>": {…}}}`. Cada impresora:

| Clave | Qué es |
|---|---|
| `printer`, `vendor`, `program` | La impresora, su paquete y el programa que la laminó |
| `status` | `sliced`, `not sliced` (con `messages`: lo que dijo el programa) o `no program to slice it here (…)` |
| `profiles` | Los perfiles de impresión y de filamento usados |
| `container` | `text` o `binary G-code (.bgcode)` |
| `thumbnails_setting` | El ajuste `thumbnails` con el que laminó el programa: qué imágenes pide la impresora |
| `thumbnails` | Las imágenes que el archivo trae. Por línea de comandos los programas no dibujan la pieza, así que aquí la lista sale vacía: lo que vale es `thumbnails_setting` |
| `templates` | `start` y `end`: `equal`, o los dos textos si la plantilla del programa no es la del paquete |
| `decision` | Si el paquete lleva para esa impresora un G-code que no es el suyo por una decisión del dueño (las gCreate), la decisión; la diferencia de plantilla es entonces la esperada |
| `pack_templates_sha256` | SHA-256 de las plantillas del paquete que se laminaron: si el paquete las cambia, la referencia de esa impresora quedó vieja y hay que laminar de nuevo |
| `converted_copy` | `start` y `end`: `equal`, `no converted copy`, o la primera línea que no coincide |
| `start` | Las líneas desde el primer `;TYPE:Custom` hasta el primer `;LAYER_CHANGE`: el inicio de la impresora ya con sus valores, el del filamento y lo que el programa agrega entre ellos (unidades, posicionamiento, modo de extrusión) |
| `end` | Las líneas desde el último `;TYPE:Custom` hasta el fin de los comandos: el fin del filamento y el de la impresora |

Antes de `;TYPE:Custom` el programa escribe además los límites de la máquina (`M201`…`M205`) y, en las Prusa, los
objetos (`M486`); no son parte del G-code de inicio y no están en la referencia.

## Resultado (2026-12-16, paquete construido desde los originales)

2427 variantes FDM. PrusaSlicer 2.9.8 y el ejecutable de OrcaSlicer 2.5.3 laminaron **1697**:

| Comparación | Igual | Distinto |
|---|---|---|
| Plantilla de inicio del programa contra la del paquete | 1697 | 0 |
| Plantilla de fin | 1697 | 0. Las 6 gCreate gMax 2 Pro y gMax 2 Dual 2in1 llevaban el fin de la gMax 2 por una decisión del 2026-12-11; el dueño la revirtió el 2026-12-16 («como la definición de fábrica de cada máquina») y ahora llevan el fin que imprime PrusaSlicer, que no apaga la cama |
| Copia convertida del inicio contra lo impreso | 793 (904 impresoras no tienen copia: su inicio necesita macros) | 0, después de corregir 224 |
| Copia convertida del fin | 839 (858 sin copia) | 0 |

**El error que encontró:** 224 impresoras (188 Voron, 10 Positron3D, 9 MakerGear y 4 Caribou de los paquetes de
PrusaSlicer; 13 Anycubic de OrcaSlicer y de Anycubic Slicer Next) escriben la temperatura en la forma antigua con el
extrusor en uso como índice: `PRINT_START EXTRUDER=[first_layer_temperature[initial_extruder]]`. El programa imprime
`PRINT_START EXTRUDER=265`. La copia convertida quedaba `EXTRUDER=[first_layer_temperature{initial_tool}]`, que ni el
motor ni el firmware entienden; ahora es `EXTRUDER={first_layer_temperature}`. La comprobación por lectura de archivos
no lo veía, porque la plantilla sí era idéntica: el error estaba en la conversión.

**365 no se pudieron laminar aquí** (quedan con `status: not sliced` y lo que dijo el programa):

| Cuántas | Por qué |
|---|---|
| 163 | El ejecutable de OrcaSlicer no carga la carpeta de perfiles de otro programa: Creality Print (69), **Bambu Studio (60: todas las Bambu Lab)**, QIDI Studio (20), Orca-Flashforge (11) y 3 sueltas. Hace falta el programa de cada fabricante; Bambu Studio no se pudo instalar en este entorno |
| 80 | El perfil de impresión o de filamento por defecto que nombra la máquina no está en el índice de su fabricante (RatRig 30, Eryone 11, WEMAKE3D 8…) |
| 29 | El perfil dice `"from": "System"` con mayúscula y la línea de comandos de OrcaSlicer lo rechaza (SeeMeCNC 28) |
| 20 | El paquete oficial `QIDITechnology.ini` 2.3.1 pone `infill_extruder = 0` y PrusaSlicer se niega a laminar («Value out of range») |
| 18 | Un valor del perfil está fuera del rango que OrcaSlicer acepta (RH3D 10, Anycubic 8) |
| 17 | Ningún filamento del paquete es compatible con la impresora (Geeetech con boquilla de 0,2 mm: 13; QIDI: 4) |
| 38 | Otros (el cubo no cabe donde lo pone el programa, `G92 E0` que el programa exige, perfiles de re3D y Kingroon con `from` mal escrito) |

Otras **365 no tienen programa que las lamine aquí**: 325 con el G-code leído de Cura (295 de los paquetes de Cura y
las 30 Geeetech que llevan el de la definición de Cura por decisión del dueño) y las 40 BlackBelt, cuyo G-code sale
del paquete convertido.

Lo que el programa rechaza es un defecto del perfil original, no del paquete; queda anotado para decidir si esas
impresoras siguen en el paquete tal como están.

## La comprobación en la CI

La CI no tiene los slicers. Con `--check-reference reference/sliced` la herramienta no lamina: para cada impresora
cuya plantilla sigue siendo la que se laminó (por su SHA-256), busca la copia convertida del paquete en las secciones
guardadas. Así un cambio del conversor no puede romper una copia convertida sin que se note. Una impresora nueva o con
la plantilla cambiada solo se cuenta («reference out of date»): hay que volver a laminar con los programas.

Qué imágenes piden las impresoras laminadas: 195 escriben archivo binario (Prusa); el ajuste más común es
`48x48/PNG,300x300/PNG` (240 impresoras), después `16x16/QOI, 313x173/QOI, 480x240/QOI, 380x285/PNG` (185, las Prusa
de pantalla grande); 405 no piden ninguna. Cada una está en `thumbnails_setting` de la referencia.

## Cómo se pasan las imágenes y los datos de la impresión (Prusa MINI)

Sale del archivo que PrusaSlicer 2.9.8 escribe para la MINI con el perfil oficial 2.5.19 y de las definiciones
públicas del formato binario de Prusa (libbgcode, `core/core.hpp`):

- **La impresora dice qué imágenes quiere** en su perfil: `thumbnails = 16x16/QOI, 220x124/QOI, 200x240/QOI,
  380x285/PNG`. El paquete lo lleva en `settings.gcode.thumbnails` de la impresora. Cada entrada es
  ancho×alto/formato (PNG, JPG o QOI); la pieza se dibuja una vez por entrada.
- **El archivo de la MINI es binario** (`binary_gcode = 1`; en el paquete, `settings.gcode.binary`): extensión
  `.bgcode`, empieza con `GCDE`, versión 1, y cada bloque lleva una suma de comprobación CRC32. Los bloques van en este
  orden: datos del archivo (quién lo produjo), **datos para la impresora**, **una imagen por bloque**, datos de la
  impresión, ajustes del slicer y el G-code en bloques. En el archivo de referencia el G-code va comprimido con
  heatshrink (ventana 12, lookahead 4) y codificado con MeatPack con comentarios; los datos, sin comprimir o con
  deflate.
- **Un bloque de imagen** lleva formato (0 PNG, 1 JPG, 2 QOI), ancho y alto, y los bytes de la imagen tal cual.
- **En un archivo de texto** (las Prusa sin binario y las demás marcas) la imagen va en comentarios antes de los
  comandos: `; thumbnail begin 16x16 <largo>` para PNG, `; thumbnail_QOI begin …` o `; thumbnail_JPG begin …`, las
  líneas de la imagen en base64 (cada una empieza con `; `) y `; thumbnail end` (o `_QOI` / `_JPG`). El número es el
  largo del texto base64.
- **Los datos que muestra la impresora** («las stats») están en el bloque de datos para la impresora (en texto, en
  comentarios al principio del archivo), una línea `clave=valor` cada uno: `printer_model`, `filament_type`,
  `nozzle_diameter`, `bed_temperature`, `temperature`, `layer_height`, `fill_density`, `max_layer_z`,
  `filament used [mm]`, `filament used [g]`, `filament used [cm3]`, `filament cost`,
  `estimated printing time (normal mode)` y `(silent mode)`, entre otros. Sin ellos la pantalla no tiene tiempo ni
  consumo que mostrar.
- **El avance durante la impresión** va en líneas `M73 P<porcentaje> R<minutos restantes>` (modo normal) y
  `M73 Q<porcentaje> S<minutos>` (modo silencioso), repartidas por todo el archivo; la primera aparece dentro del
  G-code de inicio. En el paquete, `settings.gcode.progress`.
- **`M862.3 P "[printer_model]"`** (la línea que el tester vio sin reconocer) es la comprobación de modelo: el
  programa la imprime como `M862.3 P "MINI"`. `[printer_model]` es una variable en la forma antigua, entre corchetes;
  si llega a la impresora sin reemplazar, la rechaza. Quien imprima la plantilla tiene que reemplazar las dos formas,
  `[nombre]` y `{nombre}`.

Qué tamaño usa la impresora para qué pantalla no sale de estos archivos; el perfil solo da la lista.
