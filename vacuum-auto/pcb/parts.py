# Part placement shared by the board generator. Coordinates in mm, origin = top-left board corner.
LIB = "/usr/share/kicad/footprints/"

# Screw terminals at the top edge are rotated 180 deg so the wire entry faces the board edge.
# ref: (library, footprint, x, y, rotation_deg, value, {pad: net})
PARTS = {
 "J1": ("TerminalBlock_Phoenix", "TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal", 11.08, 7, 180, "AC IN", {"1": "AC_L", "2": "AC_N"}),
 "F1": ("Fuse", "Fuseholder_Clip-5x20mm_Littelfuse_111_Inline_P20.00x5.00mm_D1.05mm_Horizontal", 11, 17, 0, "T500mA", {"1": "AC_L", "2": "AC_LF"}),
 "RV1": ("Varistor", "RV_Disc_D7mm_W3.4mm_P5mm", 14, 26, 0, "7D471K", {"1": "AC_N", "2": "AC_LF"}),
 "PS1": ("Converter_ACDC", "Converter_ACDC_Hi-Link_HLK-PMxx", 19, 33, 270, "HLK-PM01", {"1": "AC_LF", "2": "AC_N", "3": "GND", "4": "+5V"}),
 "K1": ("Relay_THT", "Relay_SPDT_SANYOU_SRD_Series_Form_C", 44, 34, 90, "SRD-05VDC-SL-C", {"1": "M1_COM", "3": "M1_NO", "5": "+5V", "2": "OUT1"}),
 "K2": ("Relay_THT", "Relay_SPDT_SANYOU_SRD_Series_Form_C", 65, 34, 90, "SRD-05VDC-SL-C", {"1": "M2_COM", "3": "M2_NO", "5": "OUT2", "2": "+5V"}),
 "K3": ("Relay_THT", "Relay_SPDT_SANYOU_SRD_Series_Form_C", 86, 34, 90, "SRD-05VDC-SL-C", {"1": "M3_COM", "3": "M3_NO", "5": "OUT3", "2": "+5V"}),
 "J2": ("TerminalBlock_Phoenix", "TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal", 49.08, 7, 180, "MOTOR1", {"1": "M1_NO", "2": "M1_COM"}),
 "J3": ("TerminalBlock_Phoenix", "TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal", 70.08, 7, 180, "MOTOR2", {"1": "M2_NO", "2": "M2_COM"}),
 "J4": ("TerminalBlock_Phoenix", "TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal", 91.08, 7, 180, "MOTOR3", {"1": "M3_NO", "2": "M3_COM"}),
 "U2": ("Package_DIP", "DIP-16_W7.62mm_Socket", 52, 60, 90, "ULN2003A", {"16": "OUT1", "15": "OUT2", "14": "OUT3", "9": "+5V", "8": "GND", "1": "IN1", "2": "IN2", "3": "IN3"}),
 "U1": ("Package_DIP", "DIP-8_W7.62mm_Socket", 49.46, 73.62, 90, "ATtiny13A", {"8": "+5V", "7": "IN1", "6": "IN2", "5": "IN3", "1": "RESET", "2": "LED", "3": "BTN", "4": "GND"}),
 "R1": ("Resistor_THT", "R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal", 44, 66, 270, "10k", {"1": "+5V", "2": "RESET"}),
 "C2": ("Capacitor_THT", "C_Disc_D5.0mm_W2.5mm_P5.00mm", 40, 66, 270, "100nF", {"1": "+5V", "2": "GND"}),
 "C1": ("Capacitor_THT", "CP_Radial_D6.3mm_P2.50mm", 12, 71, 0, "100uF 16V", {"1": "+5V", "2": "GND"}),
 "R2": ("Resistor_THT", "R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal", 51.5, 77, 270, "330", {"1": "LED", "2": "LED_EXT"}),
 "R3": ("Resistor_THT", "R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal", 55.5, 77, 270, "1k", {"1": "BTN", "2": "BTN_EXT"}),
 "J5": ("TerminalBlock_Phoenix", "TerminalBlock_Phoenix_MKDS-1,5-3-5.08_1x03_P5.08mm_Horizontal", 50, 92, 0, "PANEL", {"1": "LED_EXT", "2": "BTN_EXT", "3": "GND"}),
 "H1": ("MountingHole", "MountingHole_3.2mm_M3", 25, 5, 0, "M3", {}),
 "H2": ("MountingHole", "MountingHole_3.2mm_M3", 96.5, 60, 0, "M3", {}),
 "H3": ("MountingHole", "MountingHole_3.2mm_M3", 3.5, 94.5, 0, "M3", {}),
 "H4": ("MountingHole", "MountingHole_3.2mm_M3", 96.5, 94.5, 0, "M3", {}),
}
