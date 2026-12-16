# Notas del paquete de perfiles

Convertido desde Tisma Slicer a6b4f62 y UVtools de8580d. El G-code, las listas de impresoras y los valores por defecto
de los programas salen de OrcaSlicer 1d577ea, Creality Print 59ae8cb, Elegoo Slicer 2d507e3, Cura 5bea2f8 y
VertexSlice 1d6ad28; las Bambu Lab, de Bambu Studio 930fe93, y varias QIDI, Anycubic y Flashforge, de QIDI Studio
21d4745, Anycubic Slicer Next 6103ed8 y Orca-Flashforge c45cc82. AGPL-3.0-or-later.

## Qué cambia desde pack-2026.11.10-dcb4250

- **Valores corregidos en 80 filamentos** (Flashforge Creator 5 «@FF C5» y «@FF C5P», FLSun S1 y T1, un Prusa CORE
  One INDX): heredaban de un perfil base equivocado y tenían, por ejemplo, la primera capa a 205 °C en vez de 220, la
  boquilla a 235 en vez de 255, la cama a 60 en vez de 55, una cámara a 60 °C que el original no pide y, en 8 TPU, un
  caudal máximo de 15 mm³/s en vez de 3,2. Ahora son los del programa de origen. El G-code de inicio y de fin de las
  2296 impresoras y el de los 12 262 filamentos se compara byte por byte con el original en la CI: 0 diferencias.
- **`M204 T2500,2500` en la Prusa MINI** (y lo mismo en Eryone Thinker X400, Construct3D, CoLiDo, Kingroon KP3S 3.0 y
  WEMAKE3D): la versión convertida del G-code de inicio escribía la lista entera donde el original da un solo valor.
- **El G-code, comparado con los originales con un lector independiente del conversor.** Encontró y corrigió 36
  diferencias: 9 impresoras de Cura extruían en absoluto donde Cura extruye en relativo (Cremaker, Liquid, Farm 2CE,
  Nwa3D A5, I3 Metal Motion, Fusion3 F410, IDEX420 Duplicate); 4 no decían su firmware y ahora llevan el que usa su
  programa por defecto (M3D Enabler, mycusini 2.0); 15 plantillas que el programa original nunca imprime salieron
  (Raise3D Pro3, WonderMaker ZR Ultra, IdeaFormer IR3 V2); las Deltacomb listan solo el extrusor que usan; y 2
  filamentos PunkFil de RatRig ya no llevan una línea con una comilla suelta. La comprobación queda en la CI.
- **Purga a la medida de la cama en las Geeetech chicas** (E180, GiantArm D200, Me Creator, Me Creator 2 y Me Ducer):
  el inicio común del paquete de PrusaSlicer trazaba la línea hasta Y200, más que su cama; ahora llevan el inicio y el
  fin de la definición de Cura de cada una. Las gCreate gMax 2 Pro y gMax 2 Dual 2in1 apagan la cama al terminar
  (fin de la gMax 2 del mismo paquete). Cada inicio y fin pasa además por una auditoría de seguridad en la CI.
- **Toda impresora FDM tiene G-code de inicio y de fin, igual al de su origen.** 53 variantes no tenían inicio y 65 no
  tenían fin: las Prusa CORE One, CORE One HF, CORE One L HF y MK4S HF, las SeeMeCNC, la TwoTrees SK1 y la BLOCKS RF50
  de OrcaSlicer (su G-code escrito como lista), las gCreate gMax 1.5XT Plus y gMax 2 Pro (su paquete no lo define y
  vale el del programa) y las Fused Form, FabX Pro y Ultimaker Original de Cura (el fin calculado con una expresión).
  La Z-Bolt Classic de Cura ya apaga los calentadores al terminar (en Cura su fin es una expresión que se envía como
  texto); la Vertex Nano K8600 sale del paquete porque en Cura su G-code está comentado entero y no hay fuente correcta.
  Las Creality CR-20 y CR-20 Pro tienen cama (220 × 220, de Creality Print): su perfil de PrusaSlicer no la define.
  El G-code de la familia OrcaSlicer se lee como lo lee el programa (`\n` escrito como texto es un salto de línea: la
  Ender-3 V3 SE y todo Snapmaker Orca). La Snapmaker U1 sale de Snapmaker Orca v2.3.3. Cada plantilla de G-code del
  paquete (11 864) se compara en la CI con el texto de su fuente: 0 diferencias.
- **Bambu Lab desde su propio laminador, Bambu Studio**, en lugar de OrcaSlicer: 60 variantes (con la nueva H3C),
  16 perfiles de impresión y 77 filamentos más. Cada valor que cambia frente a OrcaSlicer está en `stats.json`
  (`official_over_replaced`). La H3C imprime con su propio G-code desde el motor dev 237dac0.
- **QIDI desde QIDI Studio** donde OrcaSlicer las traía: Q2, Q2C, X-Max 4, X-Plus 5 y la nueva X-Smart 5. Las que
  tiene el paquete propio de QIDI siguen de ahí, y X-CF Pro, X-Max y X-Plus, que QIDI Studio no tiene, de OrcaSlicer.
- **Anycubic desde Anycubic Slicer Next** donde OrcaSlicer las traía: 14 modelos (Kobra, Kobra 2, Kobra 3, Kobra S1,
  Vyper, Chiron, 4Max Pro…). Las Kobra 3 Max, 3 V2, Neo, S1 Max y X, que ese programa no tiene, siguen de OrcaSlicer.
- **Flashforge desde Orca-Flashforge** donde OrcaSlicer las traía: AD5X, Adventurer 3, 5M, 5M Pro y A5, y Guider 3
  Ultra. La Adventurer 3 ya imprime con su propio G-code y la torre de purga. Guider 2s, Guider4 y Guider4
  Pro siguen de OrcaSlicer: en el programa de Flashforge les falta el perfil de impresión o el diámetro de la boquilla.
- **Creality y Elegoo desde Creality Print y Elegoo Slicer** donde OrcaSlicer las traía: 37 modelos de Creality (K1,
  K1C, K2, Ender-3 V3, Hi, Sermoon…) y 10 de Elegoo (Centauri, Neptune 4…). Las que tienen el paquete propio de
  Creality o de Elegoo siguen de ahí. 39 impresoras más y 33 perfiles de impresión que antes quedaban afuera.
- **Como en el programa de origen, también donde el paquete de Tisma Slicer difiere:** 160 valores de filamentos de la
  familia OrcaSlicer (por ejemplo el ABS de Anycubic para la Kobra S1 Max 0.8: 220 °C, no 250) y los anchos de línea
  que OrcaSlicer da en % de la boquilla: 113 perfiles de impresión para varias boquillas van ahora uno por boquilla,
  con sus anchos (la Ender-3 V3 KE con 0,4 mm ya no imprime líneas de 0,21 mm). Cada cambio está en `stats.json`
  (`source_over_bundle`).
- **Unos 80 ajustes más llegan al motor** en vez de quedar en los suyos por defecto: soporte bajo los puentes (1040
  perfiles de impresión), estilo de soporte y árboles, patrones de superficie, anchos de cada tipo de línea, paredes
  Arachne o clásicas, velocidades y ventilador en voladizos, piel rugosa, torre de purga, etiquetas de objetos, arcos,
  miniaturas, G-code binario, temperaturas automáticas, retracción y contracción propias de cada filamento.
- **Firmware de cada impresora:** 647 variantes con Marlin 1 iban como Marlin 2, 114 con RepRapFirmware como RepRap
  genérico y 13 Repetier como Marlin; la desviación de unión (`M205 J`) solo con Marlin 2, como en el origen.
- **Impresoras de varios extrusores** (323 variantes): cuántos tiene, sus boquillas y desplazamientos, el extrusor
  del soporte, de su interfaz y de la torre de purga, la prevención de goteo y el volumen de purga.
- **Impresoras de cinta** (Creality CR-30, BlackBelt, IdeaFormer: 42 variantes) como de cinta, y la Ginger G1 como
  impresora de pellets.
- **Sin tope de velocidad que el origen no tiene:** unos 200 perfiles de impresión imprimían más lento la pared
  exterior, los puentes o el relleno de huecos.
- **Resina:** la altura de la primera capa como primera capa (antes pisaba la altura de todas).
- **Perfiles por defecto que sirven:** 385 impresoras traían por defecto un filamento y 161 un perfil de impresión que
  no eran compatibles con ellas. Ahora el de origen si sirve; si no, el primero compatible, del mismo material.
  Además, 197 impresoras (172 de Creality, entre ellas la Ender-3) no recibían el perfil de impresión que nombra su
  fuente, porque el paquete lo escribía entre comillas; ahora lo reciben.
- **G-code de filamento original** en la familia OrcaSlicer (3741 filamentos de OrcaSlicer y 316 de Creality Print),
  del programa de origen y en su dialecto, como el de las máquinas. Los valores de la máquina que el perfil no dice
  salen del valor por defecto del programa (`program_defaults`).
- **Impresoras sin perfiles de impresión:** 75 variantes, entre ellas la Bambu Lab P1S, la X1 y la X1 Carbon con 0,4 mm,
  no tenían ningún perfil de impresión: el paquete de Tisma Slicer guarda uno solo de los perfiles iguales que
  OrcaSlicer repite para cada impresora, y la lista de impresoras ahora suma las de todos. Ahora todas tienen.
- **Boquillas que faltaban:** 6 variantes nuevas (por ejemplo la AnkerMake M5 con 0,2 y 0,25 mm) de impresoras que
  venían de dos fuentes; sus perfiles ya no quedan en la variante de 0,4.
- **Datos que el paquete de Tisma Slicer perdió:** la boquilla de la Anycubic i3 Mega y la Mega S, la altura de 9
  impresoras (por ejemplo la Meltingplot MBL 480), y los límites de velocidad, aceleración y jerk por eje de 857
  variantes de la familia OrcaSlicer (más la retracción de la Elegoo Neptune y la UltiMaker 2 extended+), y los
  valores de 37 impresiones y 11 filamentos que el paquete dejó casi vacíos (por ejemplo la altura de la primera
  capa de las impresiones de Elegoo y Artillery), del programa de origen.
- **Datos de comunidad** enlazados a su modelo del paquete.
- **Camas de UltiMaker Cura:** 151 modelos de Cura traen la malla de su cama, convertida de Cura (LGPL-3.0); el paquete
  pesa unos 6 MB más.
- **Imágenes y materiales de los modelos de Creality Print y Elegoo Slicer** (12 modelos, por ejemplo la Creality
  Z2): miniatura, modelo de cama y materiales por defecto, del programa de origen.
- **Tablas de traducción:** la de OrcaSlicer da ahora los valores que tienen otro nombre en una clave con el mismo
  nombre (la costura `back` es `rear`; la piel rugosa `disabled_fuzzy` es `none`).
- **Tipo de material sin comillas:** 4682 filamentos de la familia OrcaSlicer decían `"PLA"` (con las comillas del
  archivo) en vez de `PLA`.
- **Más revisiones en la CI** (`tools/check_pack.py`): perfiles por defecto, boquilla de los perfiles de impresión,
  variantes sin fabricante, G-code de filamento de la familia OrcaSlicer, datos de comunidad, textos con comillas,
  valores que el programa de origen da y el paquete perdió, bloque de material igual a los ajustes del filamento.

El formato sigue en la versión 2: un lector anterior ignora los campos nuevos.

## Cuentas

902 modelos FDM con 2267 variantes y 156 de resina; 11 638 filamentos, 4625 perfiles de impresión (4420 del origen,
113 de ellos uno por boquilla), 484 resinas y 35 perfiles de impresión de resina. Unos 40 MB.

## Calidad

Con el motor de `dev` (05023bf):
- las 2267 variantes FDM laminan con su G-code propio (`validate.py --macros`) salvo 2, la Flashforge Adventurer 3,
  cuya torre de purga pide E relativa con E absoluta (Tisma Slicer tampoco la lamina); en las 2265 que leen su G-code
  propio cada línea fija del G-code de inicio y de fin sale igual y en el mismo orden (GM13);
- de 18 530 combinaciones de impresora, filamento e impresión fallan 16 (0,09 %), que los programas de origen
  tampoco laminan: 11 con capas más gruesas que la boquilla y 5 con una pared exterior no más ancha que la capa;
- el lector de paquetes del motor (`validate.py --reader`, como los carga la aplicación) toma cada valor de los
  19 205 perfiles; solo rechaza 35 pares de filamento e impresión que las condiciones del origen excluyen.
