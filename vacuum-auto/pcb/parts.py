# v2 placement: 2000 W motors -> 16 A relays (TE/Schrack RT1 16A, Hongfa HF115F-16A pin-compatible).
# Coordinates in mm, origin = top-left board corner. Board 97 x 63 mm.
# Screw terminals at the top edge are rotated 180 deg so the wire entry faces the board edge.
LIB = "/usr/share/kicad/footprints/"
W, H = 97, 63
RELAY_X = (29, 60.2, 91.4)          # coil pin A1 of K1..K3 (relays rotated 180: contacts on the left)
RELAY_Y = 14.1
TB2 = "TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal"
RLY = "Relay_SPST_Schrack-RT1-16A-FormA_RM5mm"

# ref: (library, footprint, x, y, rotation_deg, value, {pad: net})
PARTS = {
 "J1": ("TerminalBlock_Phoenix", TB2, 5.5, 38, 270, "AC IN", {"1": "AC_N", "2": "AC_L"}),
 "F1": ("Fuse", "Fuseholder_Clip-5x20mm_Littelfuse_111_Inline_P20.00x5.00mm_D1.05mm_Horizontal", 6, 58.5, 0, "T1A", {"1": "AC_L", "2": "AC_LF"}),
 "RV1": ("Varistor", "RV_Disc_D7mm_W3.4mm_P5mm", 12.6, 45, 90, "7D471K", {"1": "AC_LF", "2": "AC_N"}),
 "PS1": ("Converter_ACDC", "Converter_ACDC_Hi-Link_HLK-PMxx", 19.5, 40, 0, "HLK-PM01", {"1": "AC_N", "2": "AC_LF", "3": "GND", "4": "+5V"}),
 "U2": ("Package_DIP", "DIP-16_W7.62mm_Socket", 62, 42, 90, "ULN2003A", {"16": "OUT1", "15": "OUT2", "14": "OUT3", "9": "+5V", "8": "GND", "1": "IN1", "2": "IN2", "3": "IN3"}),
 "U1": ("Package_DIP", "DIP-8_W7.62mm_Socket", 59.46, 55.62, 90, "ATtiny13A", {"8": "+5V", "7": "IN1", "6": "IN2", "5": "IN3", "1": "RESET", "2": "LED", "3": "BTN", "4": "GND"}),
 "C1": ("Capacitor_THT", "CP_Radial_D5.0mm_P2.00mm", 86, 37.5, 270, "100uF 16V", {"1": "+5V", "2": "GND"}),
 "C2": ("Capacitor_THT", "C_Disc_D5.0mm_W2.5mm_P5.00mm", 58.5, 44.5, 90, "100nF", {"1": "+5V", "2": "GND"}),
 "R1": ("Resistor_THT", "R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal", 56, 48.5, 270, "10k", {"1": "+5V", "2": "RESET"}),
 "R2": ("Resistor_THT", "R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal", 70, 60.5, 0, "330", {"1": "LED", "2": "LED_EXT"}),
 "R3": ("Resistor_THT", "R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal", 70, 57.5, 0, "1k", {"1": "BTN", "2": "BTN_EXT"}),
 "J5": ("TerminalBlock_Phoenix", "TerminalBlock_Phoenix_MKDS-1,5-3-5.08_1x03_P5.08mm_Horizontal", 92, 58, 90, "PANEL", {"1": "LED_EXT", "2": "BTN_EXT", "3": "GND"}),
 "H1": ("MountingHole", "MountingHole_3.2mm_M3", 20, 5.5, 0, "M3", {}),
 "H2": ("MountingHole", "MountingHole_3.2mm_M3", 52.5, 5.5, 0, "M3", {}),
 "H3": ("MountingHole", "MountingHole_3.2mm_M3", 84, 5.5, 0, "M3", {}),
 "H4": ("MountingHole", "MountingHole_3.2mm_M3", 38, 59.5, 0, "M3", {}),
}
# relays: K1 coil A1 = +5V / A2 = OUT1; K2 A1 = OUT2 / A2 = +5V; K3 A1 = OUT3 / A2 = +5V (coil is not polarised)
COILS = {1: ("+5V", "OUT1"), 2: ("OUT2", "+5V"), 3: ("OUT3", "+5V")}
for i, x in enumerate(RELAY_X, 1):
    a1, a2 = COILS[i]
    PARTS[f"K{i}"] = ("Relay_THT", RLY, x, RELAY_Y, 180, "RT1 16A 5V (HF115F-16A)",
                      {"A1": a1, "A2": a2, "11": f"M{i}_L", "14": f"M{i}_M"})
    # terminal pin1 sits straight above contact 11, pin2 straight above contact 14
    PARTS[f"J{i + 1}"] = ("TerminalBlock_Phoenix", TB2, x - 20.3, 5.2, 180, f"MOTOR{i}", {"1": f"M{i}_L", "2": f"M{i}_M"})
