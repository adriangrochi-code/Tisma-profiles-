# Variables del G-code de las máquinas

Cada variable que usan los G-code de `gcode.templates` del paquete (`docs/FORMAT.md`, «G-code de la máquina»), por dialecto, contada en el paquete convertido. Lo genera `tools/gcode_variables.py`: no se escribe a mano.

- **Tipo** y **qué es:** como los define el programa de origen (el nombre que muestra, en inglés). Vacío si sus definiciones no la tienen: la llena el programa al laminar o la define el firmware.
- **Dónde:** en qué G-code aparece y en cuántas variantes.
- **En PrusaSlicer:** el mismo nombre si PrusaSlicer lo tiene, o el que le pone Tisma Slicer al convertir (el mismo G-code en su paquete). Vacío si ninguno lo dice.
- **Propia de la macro:** la asigna el G-code mismo (`local` o `global`).

Definiciones: PrusaSlicer 2.9.8 (9d6d124), OrcaSlicer 1d577ea, Creality Print 59ae8cb, Elegoo Slicer 2d507e3, UltiMaker Cura 5bea2f8, VertexSlice 1d6ad28.

## `prusaslicer`

133 variables.

| Variable | Tipo | Dónde | Qué es | En PrusaSlicer |
|---|---|---|---|---|
| `first_layer_temperature` | lista de enteros | `start`, `toolchange` (1126) | First layer nozzle temperature | `first_layer_temperature` |
| `first_layer_bed_temperature` | lista de enteros | `start` (1117) | First layer bed temperature | `first_layer_bed_temperature` |
| `layer_z` | número | `before_layer_change`, `layer_change`, `end`, `toolchange` (1057) | Height of the current layer above the print bed, measured to the top of the layer | `layer_z` |
| `max_layer_z` | número | `end` (663) | Maximal layer Z | `max_layer_z` |
| `max_print_height` | número | `end`, `start` (612) | Max print height | `max_print_height` |
| `z_offset` | número | `end` (584) | Z offset | `z_offset` |
| `print_bed_max` | lista de números | `start`, `end` (413) | Top-right corner of print bed bounding box | `print_bed_max` |
| `travel_speed` | número | `start`, `end`, `toolchange` (354) | Speed for travel moves (jumps between distant extrusion points) | `travel_speed` |
| `nozzle_diameter` | lista de números | `start`, `toolchange` (341) | This is the diameter of your extruder nozzle (for example: 0.5, 0.35 etc.) | `nozzle_diameter` |
| `first_layer_print_min` | lista de números | `start` (318) | Bottom-left corner of first layer bounding box | `first_layer_print_min` |
| `idle_temperature` | lista de enteros | `start`, `toolchange` (317) | Idle temperature | `idle_temperature` |
| `layer_num` | entero | `toolchange`, `layer_change`, `before_layer_change`, `end` (297) | Zero-based index of the current layer (i.e | `layer_num` |
| `first_layer_print_max` | lista de números | `start` (292) | Top-right corner of first layer bounding box | `first_layer_print_max` |
| `initial_tool` | entero | `start`, `toolchange` (252) | Zero-based index of the first extruder used in the print | `initial_tool` |
| `filament_type` | lista de textos | `start`, `toolchange`, `layer_change` (251) | The filament material type for use in custom G-codes | `filament_type` |
| `filament_abrasive` | lista de sí/no | `start` (187) | This flag means that the material is abrasive and requires a hardened nozzle | `filament_abrasive` |
| `nozzle_high_flow` | lista de sí/no | `start` (187) | High flow nozzle | `nozzle_high_flow` |
| `temperature` | lista de enteros | `start`, `toolchange`, `layer_change`, `before_layer_change` (184) | Nozzle temperature | `temperature` |
| `filament_notes` | lista de textos | `start` (182) | You can put your notes regarding the filament here | `filament_notes` |
| `chamber_temperature` | lista de enteros | `start` (166) | Chamber temperature | `chamber_temperature` |
| `next_extruder` | entero | `toolchange` (154) | Index of the extruder that is being loaded | `next_extruder` |
| `chamber_minimal_temperature` | lista de enteros | `start` (146) | Chamber minimal temperature | `chamber_minimal_temperature` |
| `retract_length` | lista de números | `start`, `toolchange` (129) | Retraction Length | `retract_length` |
| `is_extruder_used` | lista de sí/no | `start`, `end`, `layer_change` (128) | Is extruder used? | `is_extruder_used` |
| `layer_height` | número | `start` (119) | Layer height | `layer_height` |
| `initial_extruder` | entero | `start` (104) | Zero-based index of the first extruder used in the print | `initial_extruder` |
| `retract_length_toolchange` | lista de números | `start`, `toolchange` (99) | Retraction Length (Toolchange) | `retract_length_toolchange` |
| `printer_model` | texto | `start` (98) | Type of the printer | `printer_model` |
| `first_layer_height` | número o porcentaje | `start`, `toolchange` (94) | First layer height | `first_layer_height` |
| `standby_temperature_delta` | entero | `start`, `toolchange`, `layer_change` (90) | Temperature variation | `standby_temperature_delta` |
| `max_fan_speed` | lista de enteros | `start`, `toolchange` (88) | This setting represents the maximum speed of your fan | `max_fan_speed` |
| `first_layer_print_min_0` |  | `end`, `start` (84) |  |  |
| `first_layer_print_min_1` |  | `end`, `start` (84) |  |  |
| `current_extruder` | entero | `toolchange`, `start` (82) | Zero-based index of currently used extruder | `current_extruder` |
| `machine_max_acceleration_extruding` | lista de números | `start` (81) | Maximum acceleration when extruding | `machine_max_acceleration_extruding` |
| `machine_max_acceleration_retracting` | lista de números | `start` (81) | Maximum acceleration when retracting | `machine_max_acceleration_retracting` |
| `machine_max_acceleration_travel` | lista de números | `start` (80) | Maximum acceleration for travel moves | `machine_max_acceleration_travel` |
| `bed_temperature` | lista de enteros | `toolchange`, `start`, `layer_change` (76) | Bed temperature | `bed_temperature` |
| `total_layer_count` | entero | `start`, `end` (76) | Total layer count | `total_layer_count` |
| `machine_max_feedrate_x` | lista de números | `start`, `end` (73) |  | `machine_max_feedrate_x` |
| `machine_max_feedrate_z` | lista de números | `start`, `end` (73) |  | `machine_max_feedrate_z` |
| `first_layer_print_max_0` |  | `end` (72) |  |  |
| `first_layer_print_max_1` |  | `end` (72) |  |  |
| `machine_max_acceleration_e` | lista de números | `start` (72) |  | `machine_max_acceleration_e` |
| `machine_max_acceleration_x` | lista de números | `start` (72) |  | `machine_max_acceleration_x` |
| `machine_max_acceleration_y` | lista de números | `start` (72) |  | `machine_max_acceleration_y` |
| `machine_max_acceleration_z` | lista de números | `start` (72) |  | `machine_max_acceleration_z` |
| `machine_max_feedrate_e` | lista de números | `start` (72) |  | `machine_max_feedrate_e` |
| `machine_max_feedrate_y` | lista de números | `start` (72) |  | `machine_max_feedrate_y` |
| `machine_max_jerk_e` | lista de números | `start` (72) |  | `machine_max_jerk_e` |
| `machine_max_jerk_x` | lista de números | `start` (72) |  | `machine_max_jerk_x` |
| `machine_max_jerk_y` | lista de números | `start` (72) |  | `machine_max_jerk_y` |
| `machine_max_jerk_z` | lista de números | `start` (72) |  | `machine_max_jerk_z` |
| `physical_printer_preset` | texto | `start` (72) | Physical printer name | `physical_printer_preset` |
| `print_preset` | texto | `start` (72) | Print preset name | `print_preset` |
| `printer_preset` | texto | `start` (72) | Printer preset name | `printer_preset` |
| `extruded_weight_total` | número | `before_layer_change`, `layer_change` (65) | Total weight of the print | `extruded_weight_total` |
| `spiral_vase` | sí/no | `layer_change` (65) | Spiral vase | `spiral_vase` |
| `print_bed_min` | lista de números | `start` (62) | Bottom-left corner of print bed bounding box | `print_bed_min` |
| `has_wipe_tower` | sí/no | `start`, `toolchange`, `end` (60) | Has wipe tower | `has_wipe_tower` |
| `previous_extruder` | entero | `toolchange` (59) | Index of the extruder that is being unloaded | `previous_extruder` |
| `e_retracted` | lista de números | `start`, `toolchange` (56) | Retraction | `e_retracted` |
| `retract_speed` | lista de números | `toolchange`, `start` (53) | The speed for retractions (it only applies to the extruder motor) | `retract_speed` |
| `default_acceleration` | número | `toolchange` (40) | Default | `default_acceleration` |
| `disable_fan_first_layers` | lista de enteros | `toolchange` (40) | Disable fan for the first | `disable_fan_first_layers` |
| `filament_multitool_ramming` | lista de sí/no | `start` (40) | Enable ramming for multitool setups | `filament_multitool_ramming` |
| `first_layer_acceleration` | número | `toolchange` (40) | First layer | `first_layer_acceleration` |
| `max_speed_toolchange` | propia de la macro | `toolchange` (40) |  |  |
| `min_fan_speed` | lista de enteros | `toolchange` (40) | This setting represents the minimum PWM your fan needs to work | `min_fan_speed` |
| `num_extruders` | entero | `start` (40) | Number of extruders | `num_extruders` |
| `position` | lista de números | `toolchange` (40) | Position | `position` |
| `speed_toolchange` | propia de la macro | `toolchange` (40) |  |  |
| `then` |  | `toolchange` (40) |  |  |
| `total_toolchanges` | entero | `start`, `toolchange` (40) | Total number of toolchanges | `total_toolchanges` |
| `wait_for_extruder_temp` | propia de la macro | `toolchange` (40) |  |  |
| `zhop` | número | `start` (40) | Contains z-hop present at the beginning of the custom G-code block | `zhop` |
| `wipe_tower_x` |  | `toolchange` (36) |  |  |
| `wipe_tower_y` |  | `toolchange` (36) |  |  |
| `print_settings_id` | texto | `end`, `start` (29) |  | `print_settings_id` |
| `extra_loading_move` | número | `start` (21) | Extra loading distance | `extra_loading_move` |
| `parking_pos_retraction` | número | `start` (21) | Filament parking position | `parking_pos_retraction` |
| `filament_max_volumetric_speed` | lista de números | `start`, `toolchange` (20) | Max volumetric speed | `filament_max_volumetric_speed` |
| `filament_diameter` | lista de números | `start`, `toolchange` (18) | Diameter | `filament_diameter` |
| `has_single_extruder_multi_material_priming` | sí/no | `start` (17) | Has single extruder MM priming | `has_single_extruder_multi_material_priming` |
| `deretract_length` | propia de la macro | `toolchange`, `start` (16) |  |  |
| `deretract_speed` | lista de números | `start`, `toolchange` (16) | Deretraction Speed | `deretract_speed` |
| `e_restart_extra` | lista de números | `start`, `toolchange` (16) | Currently planned extra extruder priming after deretraction | `e_restart_extra` |
| `eject_temp` | propia de la macro | `start`, `toolchange` (16) |  |  |
| `external_perimeter_extrusion_width` | número o porcentaje | `start` (16) | External perimeters | `external_perimeter_extrusion_width` |
| `external_perimeter_speed` | número o porcentaje | `start` (16) | External perimeters | `external_perimeter_speed` |
| `filament_area` | propia de la macro | `toolchange`, `start` (16) |  |  |
| `filament_flush_speed` | lista de números | `start`, `toolchange` (16) | Flush speed | `filament_flush_speed` |
| `filament_flush_volume` | lista de números | `toolchange` (16) | Flush volume | `filament_flush_volume` |
| `filament_minimal_purge_on_wipe_tower` | lista de números | `toolchange` (16) | Minimal purge on wipe tower | `filament_minimal_purge_on_wipe_tower` |
| `filament_retract_length_toolchange` |  | `toolchange` (16) |  |  |
| `low_temp_types` | propia de la macro | `layer_change`, `start` (16) |  |  |
| `perimeter_flow_rate` | propia de la macro | `start` (16) |  |  |
| `perimeter_speed` | número | `start` (16) | Speed for perimeters (contours, aka vertical shells) | `perimeter_speed` |
| `probe_temp` | propia de la macro | `start` (16) |  |  |
| `purge_mm` | propia de la macro | `toolchange`, `start` (16) |  |  |
| `purge_speed_fast` | propia de la macro | `toolchange`, `start` (16) |  |  |
| `purge_speed_slow` | propia de la macro | `start`, `toolchange` (16) |  |  |
| `retract_restart_extra_toolchange` | lista de números | `start`, `toolchange` (16) | Extra length on restart | `retract_restart_extra_toolchange` |
| `retract_toolchange` | propia de la macro | `toolchange`, `start` (16) |  |  |
| `speed_tc` | propia de la macro | `toolchange`, `start` (16) |  |  |
| `target_temp` | propia de la macro | `toolchange`, `start` (16) |  |  |
| `tc_deretract_speed` | propia de la macro | `toolchange`, `start` (16) |  |  |
| `tc_retract_speed` | propia de la macro | `toolchange` (16) |  |  |
| `tool_init` | propia de la macro | `toolchange`, `start` (16) |  |  |
| `travel_max_lift` | lista de números | `toolchange` (16) | Maximum ramping lift | `travel_max_lift` |
| `travel_slope` | lista de números | `toolchange` (16) | Ramping slope angle | `travel_slope` |
| `used_tools` | propia de la macro | `start`, `layer_change` (16) |  |  |
| `wipe_tower` | sí/no | `toolchange` (16) | Enable | `wipe_tower` |
| `Checks` |  | `start` (12) |  |  |
| `Config` |  | `start` (12) |  |  |
| `Macros` |  | `start` (12) |  |  |
| `System` |  | `start` (12) |  |  |
| `directories` |  | `start` (12) |  |  |
| `filament_check` |  | `start` (12) |  |  |
| `filament_settings_id` | lista de textos | `start` (12) |  | `filament_settings_id` |
| `move` |  | `start` (12) |  |  |
| `nozzle_check` |  | `start` (12) |  |  |
| `first_layer_temperature_` |  | `start` (9) |  |  |
| `print_bed_size` | lista de números | `start` (5) | Size of the print bed bounding box | `print_bed_size` |
| `load_heightmap` |  | `start` (4) |  |  |
| `printer_settings_id` | texto | `start` (4) |  | `printer_settings_id` |
| `start_filament_gcode` | lista de textos | `start` (4) | Start G-code | `start_filament_gcode` |
| `travel_acceleration` | número | `toolchange` (4) | Travel | `travel_acceleration` |
| `day` | entero | `start` (2) | Day | `day` |
| `extruded_volume` | lista de números | `start` (2) | Volume per extruder | `extruded_volume` |
| `extrusion_width` | número o porcentaje | `start` (2) | Default extrusion width | `extrusion_width` |
| `month` | entero | `start` (2) | Month | `month` |
| `year` | entero | `start` (2) | Year | `year` |

## `orcaslicer`

242 variables.

| Variable | Tipo | Dónde | Qué es | En PrusaSlicer |
|---|---|---|---|---|
| `layer_z` | número | `before_layer_change`, `layer_change`, `toolchange`, `timelapse`, `end` (672) | Height of the current layer above the print bed, measured to the top of the layer | `layer_z` |
| `nozzle_temperature_initial_layer` | lista de enteros | `start`, `before_layer_change`, `end`, `toolchange` (483) | First layer nozzle temperature | `first_layer_temperature` |
| `bed_temperature_initial_layer_single` | entero | `start`, `before_layer_change` (413) | set by the program while slicing (GCode.cpp) | `first_layer_bed_temperature` |
| `first_layer_temperature` | lista de enteros | `start`, `toolchange` (274) | set by the program while slicing (GCode.cpp) | `first_layer_temperature` |
| `first_layer_print_min` | lista de números | `start` (264) | Bottom-left corner of the first layer bounding box | `first_layer_print_min` |
| `layer_num` | entero | `layer_change`, `before_layer_change`, `toolchange`, `wrapping_detection_gcode`, `timelapse` (238) | Index of the current layer | `layer_num` |
| `first_layer_bed_temperature` | lista de enteros | `start` (235) | set by the program while slicing (GCode.cpp) | `first_layer_bed_temperature` |
| `max_layer_z` | número | `end`, `toolchange`, `timelapse` (221) | Maximal layer Z | `max_layer_z` |
| `first_layer_print_max` | lista de números | `start` (194) | Top-right corner of the first layer bounding box | `first_layer_print_max` |
| `total_layer_count` | entero | `start`, `layer_change` (169) | Total layer count | `total_layer_count` |
| `initial_tool` | entero | `start`, `toolchange` (166) | Zero-based index of the first extruder used in the print | `initial_tool` |
| `chamber_temperature` | lista de enteros | `start`, `end` (145) | Chamber temperature | `chamber_temperature` |
| `next_extruder` | entero | `toolchange` (127) | set by the program while slicing (GCode.cpp) | `next_extruder` |
| `print_bed_max` | lista de números | `start`, `toolchange`, `end` (118) | Top-right corner of print bed bounding box | `print_bed_max` |
| `filament_type` | lista de textos | `start`, `toolchange`, `layer_change`, `before_layer_change` (110) | Filament material type | `filament_type` |
| `max_print_height` | entero | `end`, `toolchange`, `layer_change` (106) | set by the program while slicing (GCode.cpp) | `max_print_height` |
| `nozzle_temperature` | lista de enteros | `start`, `toolchange`, `before_layer_change`, `end` (105) | Nozzle temperature after the first layer | `temperature` |
| `bed_temperature_initial_layer` | lista de enteros | `start` (93) | set by the program while slicing (GCode.cpp) | `first_layer_bed_temperature` |
| `curr_bed_type` | opción | `start`, `custom` (87) | Plate types supported by the printer |  |
| `initial_layer_print_height` | número | `toolchange`, `start`, `before_layer_change` (85) | First layer height | `first_layer_height` |
| `z_offset` | número | `end`, `start` (85) | Z offset | `z_offset` |
| `new_filament_temp` | entero | `toolchange` (82) | set by the program while slicing (GCode.cpp) |  |
| `initial_no_support_extruder` | entero | `start` (78) | set by the program while slicing (Print.cpp) | `initial_extruder` |
| `first_layer_print_size` | lista de números | `start` (72) | Size of the first layer bounding box | `first_layer_print_size` |
| `old_filament_temp` | entero | `toolchange` (70) | set by the program while slicing (GCode.cpp) |  |
| `timelapse_type` | opción | `timelapse`, `layer_change` (64) | If smooth or traditional mode is selected, a timelapse video will be generated for each print |  |
| `x_after_toolchange` | número | `toolchange` (64) | set by the program while slicing (GCode.cpp) |  |
| `y_after_toolchange` | número | `toolchange` (64) | set by the program while slicing (GCode.cpp) |  |
| `z_after_toolchange` | número | `toolchange` (64) | set by the program while slicing (GCode.cpp) |  |
| `initial_layer_acceleration` | lista de números | `toolchange` (62) | This is the printing acceleration for the first layer |  |
| `flush_temperatures` | lista de enteros | `toolchange`, `start` (60) | set by the program while slicing (GCode.cpp) |  |
| `flush_volumetric_speeds` | lista de números | `toolchange`, `start`, `end` (60) | set by the program while slicing (GCode.cpp) |  |
| `previous_extruder` | entero | `toolchange` (60) | set by the program while slicing (GCode.cpp) | `previous_extruder` |
| `toolchange_count` | entero | `toolchange` (58) | set by the program while slicing (GCode.cpp) |  |
| `initial_extruder` | entero | `start`, `toolchange` (57) | Zero-based index of the first extruder used in the print | `initial_extruder` |
| `nozzle_diameter` | lista de números | `start`, `toolchange` (56) | The diameter of nozzle | `nozzle_diameter` |
| `retraction_distances_when_cut` | lista de números | `toolchange`, `start` (56) | Retraction distance when cut |  |
| `bed_temperature` | lista de enteros | `start`, `end`, `before_layer_change`, `toolchange` (55) | set by the program while slicing (GCode.cpp) | `bed_temperature` |
| `filament_max_volumetric_speed` | lista de números | `start`, `toolchange` (54) | Max volumetric speed | `filament_max_volumetric_speed` |
| `spiral_mode` | sí/no | `timelapse`, `wrapping_detection_gcode`, `layer_change`, `end` (53) | Spiral vase | `spiral_vase` |
| `new_filament_e_feedrate` | entero | `toolchange` (52) | set by the program while slicing (GCode.cpp) |  |
| `old_filament_e_feedrate` | entero | `toolchange` (52) | set by the program while slicing (GCode.cpp) |  |
| `printable_height` | número | `end` (52) | This is the maximum printable height which is limited by the height of the build area | `max_print_height` |
| `flush_length` | número | `toolchange` (51) | set by the program while slicing (GCode.cpp) |  |
| `default_acceleration` | lista de números | `toolchange`, `start` (50) | This is the default acceleration for both normal printing and travel after the first layer | `default_acceleration` |
| `outer_wall_volumetric_speed` | número | `start`, `toolchange` (49) | set by the program while slicing (GCode.cpp) |  |
| `flush_length_1` |  | `toolchange` (48) |  |  |
| `flush_length_2` |  | `toolchange` (48) |  |  |
| `flush_length_3` |  | `toolchange` (48) |  |  |
| `flush_length_4` |  | `toolchange` (48) |  |  |
| `new_retract_length_toolchange` | número | `toolchange` (48) | set by the program while slicing (GCode.cpp) |  |
| `travel_point_1_x` | número | `toolchange` (48) | set by the program while slicing (GCode.cpp) |  |
| `travel_point_1_y` | número | `toolchange` (48) | set by the program while slicing (GCode.cpp) |  |
| `travel_point_2_x` | número | `toolchange` (48) | set by the program while slicing (GCode.cpp) |  |
| `travel_point_2_y` | número | `toolchange` (48) | set by the program while slicing (GCode.cpp) |  |
| `travel_point_3_x` | número | `toolchange` (48) | set by the program while slicing (GCode.cpp) |  |
| `travel_point_3_y` | número | `toolchange` (48) | set by the program while slicing (GCode.cpp) |  |
| `long_retractions_when_cut` | lista de sí/no | `toolchange` (44) | Long retraction when cut (beta) |  |
| `temperature` | lista de enteros | `start`, `toolchange` (43) | set by the program while slicing (GCode.cpp) | `temperature` |
| `current_extruder` | entero | `toolchange`, `end`, `start` (39) | Zero-based index of currently used extruder | `current_extruder` |
| `long_retraction_when_cut` | sí/no | `toolchange`, `end` (36) | set by the program while slicing (GCode.cpp) |  |
| `old_retract_length_toolchange` | número | `toolchange` (36) | set by the program while slicing (GCode.cpp) |  |
| `retraction_distance_when_cut` | número | `toolchange`, `end` (36) | set by the program while slicing (GCode.cpp) |  |
| `travel_speed` | lista de números | `start`, `end`, `toolchange` (36) | This is the speed at which traveling is done | `travel_speed` |
| `retraction_length` | lista de números | `start`, `layer_change`, `toolchange`, `end` (35) | Retraction Length | `retract_length` |
| `filament_map` | lista de enteros | `toolchange`, `start` (32) | Filament map to extruder |  |
| `overall_chamber_temperature` | entero | `start`, `layer_change`, `toolchange` (32) | set by the program while slicing (GCode.cpp) |  |
| `filament_notes` | lista de textos | `start` (29) | You can put your notes regarding the filament here | `filament_notes` |
| `current_filament_id` | entero | `toolchange`, `layer_change`, `end` (28) | set by the program while slicing (GCode.cpp) |  |
| `current_nozzle_id` | entero | `toolchange`, `layer_change` (28) | set by the program while slicing (GCode.cpp) |  |
| `filament_cooling_before_tower` | lista de números | `toolchange` (28) | Wipe tower cooling |  |
| `initial_no_support_filament_id` |  | `start` (28) |  |  |
| `max_print_z` | entero | `start` (28) | set by the program while slicing (GCode.cpp) |  |
| `min_vitrification_temperature` | entero | `start`, `layer_change`, `toolchange` (28) | set by the program while slicing (GCode.cpp) |  |
| `next_filament_id` | entero | `toolchange` (28) | set by the program while slicing (GCode.cpp) |  |
| `next_nozzle_id` | entero | `toolchange` (28) | set by the program while slicing (GCode.cpp) |  |
| `nozzle_diameter_at_nozzle_id` | lista de números | `start`, `toolchange`, `layer_change` (28) | set by the program while slicing (GCode.cpp) |  |
| `is_extruder_used` | lista de sí/no | `start`, `layer_change`, `end` (26) | Is extruder used? | `is_extruder_used` |
| `print_bed_min` | lista de números | `start` (25) | Bottom-left corner of print bed bounding box | `print_bed_min` |
| `standby_temperature_delta` | entero | `start` (25) | Temperature variation | `standby_temperature_delta` |
| `filament_tower_interface_print_temp` | lista de enteros | `toolchange` (24) | Interface layer print temperature |  |
| `filament_tower_interface_purge_volume` | lista de números | `toolchange` (24) | Interface layer purge length |  |
| `initial_nozzle_id` |  | `start` (24) |  |  |
| `is_prime_tower_interface` | sí/no | `toolchange` (24) | set by the program while slicing (GCode.cpp) |  |
| `timelapse_inline_photo` | sí/no | `timelapse` (24) | set by the program while slicing (GCode.cpp) |  |
| `nozzle_temperature_range_high` | lista de enteros | `toolchange`, `start` (23) |  |  |
| `print_time_sec` | texto | `file_start_gcode` (22) | Print time (seconds component) |  |
| `printer_notes` | texto | `start` (22) | You can put your notes regarding the printer here | `printer_notes` |
| `print_sequence` | opción | `timelapse`, `end`, `toolchange` (21) | This determines the print sequence, allowing you to print layer-by-layer or object-by-object |  |
| `has_tpu_in_first_layer` | sí/no | `start` (20) | set by the program while slicing (GCode.cpp) |  |
| `is_all_bbl_filament` |  | `start`, `layer_change`, `toolchange` (20) |  |  |
| `long_retraction_when_ec` |  | `toolchange`, `start`, `end` (20) |  |  |
| `retract_length_toolchange` | lista de números | `toolchange` (20) | Retraction Length (Toolchange) | `retract_length_toolchange` |
| `retraction_distance_when_ec` |  | `toolchange`, `start`, `end` (20) |  |  |
| `machine_max_acceleration_extruding` | lista de números | `start` (19) | Maximum acceleration for extruding | `machine_max_acceleration_extruding` |
| `machine_max_acceleration_retracting` | lista de números | `start` (19) | Maximum acceleration for retracting | `machine_max_acceleration_retracting` |
| `adaptive_bed_mesh_max` | lista de números | `start` (18) | set by the program while slicing (GCode.cpp) | `first_layer_print_max` |
| `adaptive_bed_mesh_min` | lista de números | `start` (18) | set by the program while slicing (GCode.cpp) | `first_layer_print_min` |
| `layer_height` | número | `before_layer_change`, `start`, `file_start_gcode` (17) | This is the height for each layer | `layer_height` |
| `z_hop` | lista de números | `toolchange` (17) | Z-hop height | `retract_lift` |
| `additional_cooling_fan_speed` | lista de enteros | `layer_change`, `toolchange`, `start` (16) | Fan speed |  |
| `bed_mesh_probe_count` | lista de enteros | `start` (16) | set by the program while slicing (GCode.cpp) |  |
| `chamber_temperatures` |  | `start` (16) |  |  |
| `cooling_filter_enabled` | sí/no | `start` (16) | Use cooling filter |  |
| `curr_physical_extruder_id` | entero | `timelapse` (16) | set by the program while slicing (GCode.cpp) |  |
| `during_print_exhaust_fan_speed` | lista de enteros | `start`, `layer_change` (16) | Speed of exhaust fan during printing |  |
| `farthest_point_timelapse_enabled` | sí/no | `timelapse` (16) | set by the program while slicing (GCode.cpp) |  |
| `first_non_support_filaments` | lista de enteros | `start` (16) | set by the program while slicing (GCode.cpp) |  |
| `has_timelapse_safe_pos` | sí/no | `timelapse` (16) | set by the program while slicing (GCode.cpp) |  |
| `idle_temperature` | lista de enteros | `start` (16) | Idle temperature | `idle_temperature` |
| `initial_no_support_hotend` |  | `start` (16) |  |  |
| `most_used_physical_extruder_id` | entero | `timelapse` (16) | set by the program while slicing (GCode.cpp) |  |
| `next_hotend` | entero | `toolchange` (16) | set by the program while slicing (GCode.cpp) |  |
| `timelapse_pos_x` | entero | `timelapse` (16) | set by the program while slicing (GCode.cpp) |  |
| `timelapse_pos_y` | entero | `timelapse` (16) | set by the program while slicing (GCode.cpp) |  |
| `travel_acceleration` | lista de números | `toolchange` (16) | Acceleration of travel moves | `travel_acceleration` |
| `wipe_avoid_perimeter` | sí/no | `toolchange` (16) | set by the program while slicing (GCode.cpp) |  |
| `wipe_avoid_pos_x` | número | `toolchange` (16) | set by the program while slicing (GCode.cpp) |  |
| `extruded_weight_total` | número | `before_layer_change`, `layer_change` (13) | Total weight of the print | `extruded_weight_total` |
| `current_hotend` | entero | `toolchange`, `end` (12) | set by the program while slicing (GCode.cpp) |  |
| `first_filaments` | lista de enteros | `start` (12) | set by the program while slicing (GCode.cpp) |  |
| `first_layer_center_no_wipe_tower` | lista de números | `timelapse`, `end` (12) | set by the program while slicing (GCode.cpp) |  |
| `hold_chamber_temp_for_flat_print` | sí/no | `start` (12) | set by the program while slicing (GCode.cpp) |  |
| `hotend_cooling_rate` | lista de números | `toolchange` (12) |  |  |
| `hotend_heating_rate` | lista de números | `toolchange` (12) |  |  |
| `initial_filament_id` |  | `start` (12) |  |  |
| `new_extruder_retracted_length` | número | `toolchange` (12) | set by the program while slicing (GCode.cpp) |  |
| `nozzle_volume_types` | lista de textos | `toolchange` (12) | set by the program while slicing (GCode.cpp) |  |
| `outer_wall_acceleration` | lista de números | `start` (12) | Acceleration of outer wall: using a lower value can improve quality |  |
| `print_bed_size` | lista de números | `start` (12) | Size of the print bed bounding box | `print_bed_size` |
| `print_time_day` | texto | `file_start_gcode` (12) | Print time (days component) |  |
| `print_time_hour` | texto | `file_start_gcode` (12) | Print time (hours component) |  |
| `print_time_minute` | texto | `file_start_gcode` (12) | Print time (minutes component) |  |
| `scan_first_layer` | sí/no | `start` (12) | Scan first layer |  |
| `toolchange_z` | número | `toolchange` (12) | set by the program while slicing (GCode.cpp) | `toolchange_z` |
| `z_hop_types` | lista de opciones | `toolchange` (12) | Type of Z-hop |  |
| `machine_max_acceleration_travel` | lista de números | `start` (11) | Maximum acceleration for travel | `machine_max_acceleration_travel` |
| `notes` | texto | `start` (10) | Configuration notes | `notes` |
| `additional_fan_full_speed_layer` | lista de enteros | `layer_change`, `toolchange` (8) | Full fan speed at layer |  |
| `close_additional_fan_first_x_layers` | lista de enteros | `layer_change`, `toolchange` (8) | For the first |  |
| `filament_ids` | lista de textos | `start`, `toolchange` (8) |  |  |
| `first_x_layer_fan_speed` | lista de números | `layer_change`, `toolchange` (8) | Special auxiliary cooling fan speed, effective only for the first x layers |  |
| `in_head_wrap_detect_zone` |  | `timelapse` (8) |  |  |
| `max_additional_fan` |  | `layer_change`, `toolchange` (8) |  |  |
| `filament_diameter` | lista de números | `start`, `toolchange` (7) | Diameter | `filament_diameter` |
| `filament_settings_id` | lista de textos | `start`, `layer_change` (7) |  | `filament_settings_id` |
| `nozzle_temperature_initial_layer_0` |  | `start` (7) |  | `first_layer_temperature` |
| `nozzle_temperature_initial_layer_1` |  | `start` (7) |  |  |
| `enable_prime_tower` | sí/no | `toolchange`, `start` (6) | Enable |  |
| `then` |  | `toolchange` (6) |  |  |
| `extra_loading_move` | número | `start` (5) | Extra loading distance | `extra_loading_move` |
| `extrude_length_` | propia de la macro | `toolchange` (5) |  |  |
| `flush_length_` | propia de la macro | `toolchange` (5) |  |  |
| `hot_plate_temp_initial_layer` | lista de enteros | `start` (5) | First layer bed temperature | `first_layer_bed_temperature` |
| `loops_` | propia de la macro | `toolchange` (5) |  |  |
| `max_speed_toolchange` | propia de la macro | `toolchange` (5) |  |  |
| `parking_pos_retraction` | número | `start` (5) | Filament parking position | `parking_pos_retraction` |
| `position` | lista de números | `toolchange` (5) | Position | `position` |
| `speed_toolchange` | propia de la macro | `toolchange` (5) |  |  |
| `wait_for_extruder_temp` | propia de la macro | `toolchange` (5) |  |  |
| `adaptive_bed_mesh_margin` | número | `start` (4) | Mesh margin |  |
| `bed_mesh_algo` |  | `start` (4) |  | `bicubic` |
| `clear_to_x0` | sí/no | `timelapse` (4) | set by the program while slicing (GCode.cpp) |  |
| `curr_y_acceleration_limit` | número | `layer_change` (4) | set by the program while slicing (GCode.cpp) |  |
| `filament_pre_cooling_temperature_nc` | lista de enteros | `toolchange` (4) | Hotend change |  |
| `filament_retract_length_nc` | lista de números | `toolchange` (4) | length when change hotend |  |
| `fins_extrude_safe_temp` |  | `start`, `toolchange` (4) |  |  |
| `first_non_support_hotend` | lista de enteros | `start` (4) | set by the program while slicing (GCode.cpp) |  |
| `has_wipe_tower` | sí/no | `toolchange` (4) | Has wipe tower | `has_wipe_tower` |
| `initial_layer_travel_acceleration` | lista de números o porcentajes | `toolchange` (4) | First layer travel |  |
| `initial_no_support_nozzle_id` |  | `start` (4) |  |  |
| `print_settings_id` | texto | `end` (4) |  | `print_settings_id` |
| `temperature_vitrification` | lista de enteros | `start`, `toolchange` (4) | Softening temperature |  |
| `time_flush_` | propia de la macro | `toolchange` (4) |  |  |
| `wipe_tower_center_pos_valid` | sí/no | `start`, `toolchange` (4) | set by the program while slicing (GCode.cpp) |  |
| `wipe_tower_center_pos_x` | número | `start`, `toolchange` (4) | set by the program while slicing (GCode.cpp) |  |
| `wipe_tower_center_pos_y` | número | `start`, `toolchange` (4) | set by the program while slicing (GCode.cpp) |  |
| `machine_max_speed_x` | lista de números | `start`, `end` (3) |  |  |
| `machine_max_speed_z` | lista de números | `start`, `end` (3) |  |  |
| `pressure_advance` | lista de números | `start` (3) | Pressure advance (Klipper) AKA Linear advance factor (Marlin) |  |
| `print_time_total_sec` | texto | `file_start_gcode` (3) | Print time (total seconds) |  |
| `required_nozzle_HRC` | lista de enteros | `start` (3) | Required nozzle HRC |  |
| `retraction_speed` | lista de números | `toolchange`, `start` (3) | Speed for retracting filament from the nozzle |  |
| `total_toolchanges` | entero | `start` (3) | Total tool changes | `total_toolchanges` |
| `used_filament_length` | texto | `file_start_gcode` (3) | Filament length (meters) |  |
| `chamber_minimal_temperature` | lista de enteros | `start` (2) | Chamber minimal temperature | `chamber_minimal_temperature` |
| `deretract_length` | propia de la macro | `toolchange`, `start` (2) |  |  |
| `deretraction_speed` | lista de números | `start`, `toolchange` (2) | Speed for reloading filament into the nozzle |  |
| `e_retracted` | lista de números | `toolchange`, `start` (2) | Retraction | `e_retracted` |
| `eject_temp` | propia de la macro | `start`, `toolchange` (2) |  |  |
| `extruded_volume` | lista de números | `start` (2) | Volume per extruder | `extruded_volume` |
| `fan_max_speed` | lista de números | `start`, `toolchange` (2) | The part cooling fan speed may be increased when auto cooling is enabled |  |
| `filament_area` | propia de la macro | `start`, `toolchange` (2) |  |  |
| `filament_flush_volumetric_speed` | lista de números | `start`, `toolchange` (2) | Flush volumetric speed |  |
| `filament_minimal_purge_on_wipe_tower` | lista de números | `toolchange` (2) | Minimal purge on wipe tower | `filament_minimal_purge_on_wipe_tower` |
| `filament_retract_length_toolchange` |  | `toolchange` (2) |  |  |
| `first_layer_height` | número | `start` (2) | set by the program while slicing (GCode.cpp) | `first_layer_height` |
| `inner_wall_speed` | lista de números | `start` (2) | This is the speed for inner walls |  |
| `low_temp_types` | propia de la macro | `layer_change`, `start` (2) |  |  |
| `machine_max_acceleration_e` | lista de números | `start` (2) |  | `machine_max_acceleration_e` |
| `machine_max_acceleration_x` | lista de números | `start` (2) |  | `machine_max_acceleration_x` |
| `machine_max_acceleration_y` | lista de números | `start` (2) |  | `machine_max_acceleration_y` |
| `machine_max_acceleration_z` | lista de números | `start` (2) |  | `machine_max_acceleration_z` |
| `machine_max_jerk_e` | lista de números | `start` (2) |  | `machine_max_jerk_e` |
| `machine_max_jerk_x` | lista de números | `start` (2) |  | `machine_max_jerk_x` |
| `machine_max_jerk_y` | lista de números | `start` (2) |  | `machine_max_jerk_y` |
| `machine_max_jerk_z` | lista de números | `start` (2) |  | `machine_max_jerk_z` |
| `machine_max_speed_e` | lista de números | `start` (2) |  |  |
| `machine_max_speed_y` | lista de números | `start` (2) |  |  |
| `outer_wall_line_width` | número o porcentaje | `start` (2) | Line width of outer wall |  |
| `outer_wall_speed` | lista de números | `start` (2) | This is the printing speed for the outer walls of parts |  |
| `perimeter_flow_rate` | propia de la macro | `start` (2) |  |  |
| `print_preset` | texto | `start` (2) | Print preset name | `print_preset` |
| `printer_model` | texto | `start` (2) | Type of the printer | `printer_model` |
| `probe_temp` | propia de la macro | `start` (2) |  |  |
| `purge_mm` | propia de la macro | `start`, `toolchange` (2) |  |  |
| `purge_speed_fast` | propia de la macro | `start`, `toolchange` (2) |  |  |
| `purge_speed_slow` | propia de la macro | `start`, `toolchange` (2) |  |  |
| `retract_restart_extra_toolchange` | lista de números | `start`, `toolchange` (2) | Extra length on restart (Toolchange) | `retract_restart_extra_toolchange` |
| `retract_toolchange` | propia de la macro | `toolchange`, `start` (2) |  |  |
| `speed_tc` | propia de la macro | `toolchange`, `start` (2) |  |  |
| `target_temp` | propia de la macro | `toolchange`, `start` (2) |  |  |
| `tc_deretract_speed` | propia de la macro | `toolchange`, `start` (2) |  |  |
| `tc_retract_speed` | propia de la macro | `toolchange` (2) |  |  |
| `tool_init` | propia de la macro | `toolchange`, `start` (2) |  |  |
| `travel_slope` | lista de números | `toolchange` (2) | Traveling angle for Slope and Spiral Z-hop type | `travel_slope` |
| `used_tools` | propia de la macro | `start`, `layer_change` (2) |  |  |
| `EXTRUDE_SPEED_` | propia de la macro | `toolchange` (1) |  |  |
| `UNWIND_SPEED_` | propia de la macro | `toolchange` (1) |  |  |
| `curr_t` | propia de la macro | `toolchange` (1) |  |  |
| `enable_pressure_advance` | lista de sí/no | `start` (1) | Enable pressure advance |  |
| `first_flush_volume` | número | `toolchange` (1) | set by the program while slicing (GCode.cpp) |  |
| `index_` | propia de la macro | `toolchange` (1) |  |  |
| `initial_layer_speed` | lista de números | `start` (1) | This is the speed for the first layer except for solid infill sections |  |
| `input_filename_base` | texto | `start` (1) | Input filename without extension | `input_filename_base` |
| `line_width` | número o porcentaje | `start` (1) | Default line width if other line widths are set to 0 |  |
| `minimal_extrude_` | propia de la macro | `toolchange` (1) |  |  |
| `next_t` | propia de la macro | `toolchange` (1) |  |  |
| `nozzle_temperature_range_low` | lista de enteros | `start` (1) |  |  |
| `step_from_` | propia de la macro | `toolchange` (1) |  |  |
| `step_into_` | propia de la macro | `toolchange` (1) |  |  |
| `tab_step_time_` | propia de la macro | `toolchange` (1) |  |  |

## `crealityprint`

43 variables.

| Variable | Tipo | Dónde | Qué es | En PrusaSlicer |
|---|---|---|---|---|
| `layer_z` | número | `before_layer_change`, `layer_change`, `timelapse` (74) | Height of the current layer above the print bed, measured to the top of the layer | `layer_z` |
| `nozzle_temperature_initial_layer` | lista de enteros | `start` (74) | Initial layer nozzle temperature | `first_layer_temperature` |
| `bed_temperature_initial_layer_single` | entero | `start` (66) | set by the program while slicing (GCode.cpp) | `first_layer_bed_temperature` |
| `z_after_toolchange` | número | `toolchange` (57) | set by the program while slicing (GCode.cpp) |  |
| `initial_no_support_extruder` |  | `start`, `toolchange` (56) |  | `initial_extruder` |
| `filament_max_volumetric_speed` | lista de números | `start`, `toolchange` (35) | Max volumetric speed | `filament_max_volumetric_speed` |
| `initial_extruder` | entero | `start` (35) | Zero-based index of the first extruder used in the print | `initial_extruder` |
| `print_sequence` | opción | `end`, `toolchange`, `timelapse` (25) | Print sequence, layer by layer or object by object |  |
| `max_layer_z` | número | `end`, `toolchange` (23) | Maximal layer z | `max_layer_z` |
| `new_filament_temp` | entero | `toolchange` (10) | set by the program while slicing (GCode.cpp) |  |
| `next_extruder` | entero | `toolchange` (10) | set by the program while slicing (GCode.cpp) | `next_extruder` |
| `previous_extruder` | entero | `toolchange` (10) | set by the program while slicing (GCode.cpp) | `previous_extruder` |
| `flush_length_1` |  | `toolchange` (9) |  |  |
| `flush_length_2` |  | `toolchange` (9) |  |  |
| `flush_length_3` |  | `toolchange` (9) |  |  |
| `flush_length_4` |  | `toolchange` (9) |  |  |
| `flush_length_5` |  | `toolchange` (9) |  |  |
| `layer_num` | entero | `timelapse`, `toolchange` (9) | Index of the current layer | `layer_num` |
| `long_retractions_when_cut` | lista de sí/no | `toolchange` (9) | Long retraction when cut(experimental) |  |
| `new_retract_length_toolchange` | número | `toolchange` (9) | set by the program while slicing (GCode.cpp) |  |
| `nozzle_temperature_range_high` | lista de enteros | `toolchange`, `start` (9) | Max |  |
| `old_retract_length_toolchange` | número | `toolchange` (9) | set by the program while slicing (GCode.cpp) |  |
| `retraction_distances_when_cut` | lista de números | `toolchange` (9) | Retraction distance when cut |  |
| `toolchange_count` | entero | `toolchange` (9) | set by the program while slicing (GCode.cpp) |  |
| `new_filament_e_feedrate` | entero | `toolchange` (8) | set by the program while slicing (GCode.cpp) |  |
| `old_filament_e_feedrate` | entero | `toolchange` (8) | set by the program while slicing (GCode.cpp) |  |
| `spiral_mode` | sí/no | `timelapse` (8) | Spiral vase | `spiral_vase` |
| `bed_temperature_initial_layer` | lista de enteros | `start` (6) | set by the program while slicing (GCode.cpp) | `first_layer_bed_temperature` |
| `outer_wall_volumetric_speed` | número | `start` (6) | set by the program while slicing (GCode.cpp) |  |
| `prime_tower_width` | número | `toolchange` (6) | Width of prime tower |  |
| `wipe_tower_outer_wall_x` | número | `toolchange` (6) | set by the program while slicing (GCode.cpp) |  |
| `wipe_tower_outer_wall_y` | número | `toolchange` (6) | set by the program while slicing (GCode.cpp) |  |
| `wipe_tower_random_num` | número | `toolchange` (6) | set by the program while slicing (GCode.cpp) |  |
| `multicolor_method` | sí/no | `start`, `toolchange` (5) | multicolor method |  |
| `position` | lista de números | `toolchange`, `end` (5) | Position | `position` |
| `retract_length_toolchange` | lista de números | `start` (5) | Retraction Length (Toolchange) | `retract_length_toolchange` |
| `max_print_height` | entero | `end` (2) | set by the program while slicing (GCode.cpp) | `max_print_height` |
| `print_bed_max` | lista de números | `end` (2) | Top-right corner of print bed bounding box | `print_bed_max` |
| `printable_height` | número | `end` (2) | Maximum printable height which is limited by mechanism of printer | `max_print_height` |
| `travel_speed` | lista de números | `end` (2) | Speed of travel which is faster and without extrusion | `travel_speed` |
| `z_offset` | número | `end` (2) | Z offset | `z_offset` |
| `new_retract_length` | número | `toolchange` (1) | set by the program while slicing (GCode.cpp) |  |
| `retraction_length` | lista de números | `toolchange` (1) | Retraction Length | `retract_length` |

## `elegooslicer`

39 variables.

| Variable | Tipo | Dónde | Qué es | En PrusaSlicer |
|---|---|---|---|---|
| `layer_z` | número | `before_layer_change`, `toolchange`, `layer_change` (66) | Height of the current layer above the print bed, measured to the top of the layer | `layer_z` |
| `bed_temperature_initial_layer_single` | entero | `start`, `layer_change`, `before_layer_change` (65) | set by the program while slicing (GCode.cpp) | `first_layer_bed_temperature` |
| `layer_num` | entero | `layer_change`, `before_layer_change` (65) | Index of the current layer | `layer_num` |
| `max_layer_z` | número | `end`, `toolchange` (65) | Maximal layer Z | `max_layer_z` |
| `nozzle_temperature_initial_layer` | lista de enteros | `start` (65) | First layer nozzle temperature | `first_layer_temperature` |
| `print_bed_max` | lista de números | `start`, `end`, `layer_change` (65) | Top-right corner of print bed bounding box | `print_bed_max` |
| `printable_height` | número | `end`, `toolchange` (65) | Maximum printable height which is limited by mechanism of printer | `max_print_height` |
| `total_layer_count` | entero | `start`, `layer_change` (65) | Total layer count | `total_layer_count` |
| `initial_extruder` | entero | `start` (58) | Zero-based index of the first extruder used in the print | `initial_extruder` |
| `curr_bed_type` | opción | `start` (57) | Bed types supported by the printer |  |
| `filament_type` | lista de textos | `start` (57) | The material type of filament | `filament_type` |
| `printer_model` | texto | `start` (57) | Type of the printer | `printer_model` |
| `travel_speed` | número | `end` (49) | Speed of travel which is faster and without extrusion | `travel_speed` |
| `first_layer_print_min` | lista de números | `start`, `layer_change`, `before_layer_change` (18) | Bottom-left corner of the first layer bounding box | `first_layer_print_min` |
| `filament_max_volumetric_speed` | lista de números | `start` (16) | Max volumetric speed | `filament_max_volumetric_speed` |
| `initial_no_support_extruder` |  | `start` (16) |  | `initial_extruder` |
| `outer_wall_acceleration` | número | `start` (16) | Acceleration of outer wall |  |
| `next_extruder` | entero | `toolchange` (14) | set by the program while slicing (GCode.cpp) | `next_extruder` |
| `z_offset` | número | `end` (13) | Z offset | `z_offset` |
| `flush_length` | número | `toolchange` (12) | set by the program while slicing (GCode.cpp) |  |
| `new_filament_e_feedrate` | entero | `toolchange` (12) | set by the program while slicing (GCode.cpp) |  |
| `new_filament_temp` | entero | `toolchange` (12) | set by the program while slicing (GCode.cpp) |  |
| `nozzle_temperature_range_high` | lista de enteros | `toolchange` (12) |  |  |
| `old_filament_e_feedrate` | entero | `toolchange` (12) | set by the program while slicing (GCode.cpp) |  |
| `old_filament_temp` | entero | `toolchange` (12) | set by the program while slicing (GCode.cpp) |  |
| `first_layer_print_max` | lista de números | `start`, `layer_change`, `before_layer_change` (10) | Top-right corner of the first layer bounding box | `first_layer_print_max` |
| `adaptive_bed_mesh_max` | lista de números | `start` (8) | set by the program while slicing (GCode.cpp) | `first_layer_print_max` |
| `adaptive_bed_mesh_min` | lista de números | `start` (8) | set by the program while slicing (GCode.cpp) | `first_layer_print_min` |
| `bed_mesh_algo` |  | `start` (8) |  |  |
| `bed_mesh_probe_count` | lista de enteros | `start` (8) | set by the program while slicing (GCode.cpp) |  |
| `bed_temperature` | lista de enteros | `start` (8) | set by the program while slicing (GCode.cpp) | `bed_temperature` |
| `bed_temperature_initial_layer` | lista de enteros | `start` (8) | set by the program while slicing (GCode.cpp) | `first_layer_bed_temperature` |
| `enable_pressure_advance` | lista de sí/no | `start` (8) | Enable pressure advance |  |
| `pressure_advance` | lista de números | `start` (8) | Pressure advance (Klipper) AKA Linear advance factor (Marlin) |  |
| `parallel_printheads_count` | entero | `start`, `layer_change` (4) | Parallel printheads count |  |
| `enable_prime_tower` | sí/no | `end`, `toolchange` (2) | Enable |  |
| `initial_tool` | entero | `start` (2) | Zero-based index of the first extruder used in the print | `initial_tool` |
| `first_layer_temperature` | lista de enteros | `start` (1) | set by the program while slicing (GCode.cpp) | `first_layer_temperature` |
| `is_extruder_used` | lista de sí/no | `start` (1) | Is extruder used? | `is_extruder_used` |

## `cura`

33 variables.

| Variable | Tipo | Dónde | Qué es | En PrusaSlicer |
|---|---|---|---|---|
| `material_print_temperature_layer_0` | número | `start` (95) | Printing Temperature Initial Layer | `first_layer_temperature` |
| `material_bed_temperature_layer_0` | número | `start` (81) | Build Plate Temperature Initial Layer | `first_layer_bed_temperature` |
| `machine_depth` | número | `end` (31) | Machine Depth |  |
| `material_print_temperature` | número | `start` (26) | Printing Temperature | `temperature` |
| `material_bed_temperature` | número | `start` (19) | Build Plate Temperature | `bed_temperature` |
| `speed_travel` | número | `start`, `end` (19) | Travel Speed | `travel_speed` |
| `material_type` | texto | `start` (14) | Material Type | `filament_type` |
| `infill_sparse_density` | número | `start` (12) | Infill Density |  |
| `date` |  | `start` (7) | set by Cura when slicing (StartSliceJob.py) |  |
| `machine_name` | texto | `start` (7) | Machine Type |  |
| `time` |  | `start` (7) | set by Cura when slicing (StartSliceJob.py) |  |
| `build_volume_temperature` | número | `start` (6) | Build Volume Temperature |  |
| `day` |  | `start` (5) | set by Cura when slicing (StartSliceJob.py) | `day` |
| `filament_weight` |  | `start` (5) |  |  |
| `initial_extruder_nr` |  | `start` (5) |  | `initial_extruder` |
| `layer_height` | número | `start` (5) | Layer Height | `layer_height` |
| `wall_thickness` | número | `start` (5) | Wall Thickness |  |
| `layer_height_0` | número | `start` (4) | Initial Layer Height | `first_layer_height` |
| `machine_height` | número | `end` (4) | Machine Height |  |
| `machine_nozzle_size` | número | `start` (4) | Nozzle Diameter | `nozzle_diameter` |
| `material_name` | texto | `start` (4) | Material Name | `filament_settings_id` |
| `material_standby_temperature` | número | `start`, `end` (4) | Standby Temperature |  |
| `print_bed_temperature` |  | `start` (4) | set by Cura when slicing (StartSliceJob.py) | `bed_temperature` |
| `print_time` |  | `start` (2) |  | `print_time` |
| `filament_amount` |  | `start` (1) |  |  |
| `filament_cost` |  | `start` (1) |  | `filament_cost` |
| `jobname` |  | `end` (1) | set by Cura when slicing (StartSliceJob.py) |  |
| `print_temperature` |  | `start` (1) | set by Cura when slicing (StartSliceJob.py) |  |
| `purge_distance` |  | `extruder_start` (1) |  |  |
| `retraction_hop_height_after_extruder_switch` |  | `extruder_start` (1) |  |  |
| `switch_extruder_retraction_amount` | número | `extruder_start` (1) | Nozzle Switch Retraction Distance |  |
| `top_bottom_thickness` | número | `start` (1) | Top/Bottom Thickness |  |
| `z` |  | `start` (1) |  |  |
