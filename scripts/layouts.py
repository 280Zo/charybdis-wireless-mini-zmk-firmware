"""
Add a new layout mapping:
1. Create a dict for QWERTY->NEWLAYOUT
2. Create the reverse with {v: k for k, v in ...}
3. Add both to LAYOUT_MAPS as (src, dst): mapping

A name is a keycode of the BASE layer. A name that starts with & is a whole binding,
for a layout that moves punctuation: &mm_cm_sc is comma, &mm_pr_col is period and
&mm_qm_ex is the question mark. Only keys bound with &kp can change to or from one.
"""

# QWERTY -> Colemak DH
QWERTY_TO_COLEMAK_DH = {
    'Q': 'Q', 'W': 'W', 'E': 'F', 'R': 'P', 'T': 'B', 'Y': 'J', 'U': 'L', 'I': 'U', 'O': 'Y', 'P': 'APOS',
    'A': 'A', 'S': 'R', 'D': 'S', 'F': 'T', 'G': 'G', 'H': 'M', 'J': 'N', 'K': 'E', 'L': 'I', 'SEMICOLON': 'O',
    'Z': 'Z', 'X': 'X', 'C': 'C', 'V': 'D', 'B': 'V', 'N': 'K', 'M': 'H',
}

# Colemak DH -> QWERTY
COLEMAK_DH_TO_QWERTY = {v: k for k, v in QWERTY_TO_COLEMAK_DH.items()}

# QWERTY -> Graphite
QWERTY_TO_GRAPHITE = {
    'Q': 'B', 'W': 'L', 'E': 'D', 'R': 'W', 'T': "Z", 'Y': "SQT", 'U': 'F', 'I': 'O', 'O': 'U', 'P': 'J',
    'A': 'N', 'S': 'R', 'D': 'T', 'F': 'S', 'G': 'G', 'H': 'Y', 'J': 'H', 'K': 'A', 'L': 'E', 'SEMICOLON': 'I',
    'Z': 'Q', 'X': 'X', 'C': 'M', 'V': 'C', 'B': 'V', 'N': 'K', 'M': 'P',
}

# Graphite -> QWERTY
GRAPHITE_TO_QWERTY = {v: k for k, v in QWERTY_TO_GRAPHITE.items()}

# QWERTY -> Canary Ortho (https://github.com/Apsu/Canary)
QWERTY_TO_CANARY_ORTHO = {
    'Q': 'W', 'W': 'L', 'E': 'Y', 'R': 'P', 'T': "B", 'Y': "Z", 'U': 'F', 'I': 'O', 'O': 'U', 'P': 'APOS',
    'A': 'C', 'S': 'R', 'D': 'S', 'F': 'T', 'G': 'G', 'H': 'M', 'J': 'N', 'K': 'E', 'L': 'I', 'SEMICOLON': 'A',
    'Z': 'Q', 'X': 'J', 'C': 'V', 'V': 'D', 'B': 'K', 'N': 'X', 'M': 'H',
    '&mm_cm_sc': '&mm_qm_ex', '&mm_pr_col': '&mm_cm_sc', '&mm_qm_ex': '&mm_pr_col',
}

# Canary Ortho -> QWERTY
CANARY_ORTHO_TO_QWERTY = {v: k for k, v in QWERTY_TO_CANARY_ORTHO.items()}

# QWERTY -> RSTHD (https://simn.me/rsthd/)
# E is on the left thumb, so Backspace moves to the Del key.
QWERTY_TO_RSTHD = {
    'Q': 'J', 'W': 'C', 'E': 'Y', 'R': 'F', 'T': 'K', 'Y': 'Z', 'U': 'L', 'I': '&mm_cm_sc', 'O': 'U', 'P': 'Q',
    'A': 'R', 'S': 'S', 'D': 'T', 'F': 'H', 'G': 'D', 'H': 'M', 'J': 'N', 'K': 'A', 'L': 'I', 'SEMICOLON': 'O',
    'Z': '&mm_qm_ex', 'X': 'V', 'C': 'G', 'V': 'P', 'B': 'B', 'N': 'X', 'M': 'W',
    '&mm_cm_sc': '&mm_pr_col', '&mm_pr_col': 'SQT', '&mm_qm_ex': 'MINUS',
    'BACKSPACE': 'E', 'DEL': '&mm_bs_del',
}

# RSTHD -> QWERTY
RSTHD_TO_QWERTY = {v: k for k, v in QWERTY_TO_RSTHD.items()}

# QWERTY -> Hands Down Promethium
# (https://github.com/moutis/HandsDown/blob/main/JSON/HandsDownNeu/hands-down-promethium.ts.eu.ergodox.json)
# This is the published version. Its creator's own keyboards swap the top and bottom rows.
# R is on the left thumb, so Backspace moves to the Del key. The original types Q and Z
# with combos. Here they take the keys of ; and ", which are Shift + comma and Shift + '.
QWERTY_TO_HANDS_DOWN = {
    'Q': 'F', 'W': 'P', 'E': 'D', 'R': 'L', 'T': 'X', 'Y': 'Q', 'U': 'U', 'I': 'O', 'O': 'Y', 'P': 'B',
    'A': 'S', 'S': 'N', 'D': 'T', 'F': 'H', 'G': 'K', 'H': '&mm_cm_sc', 'J': 'A', 'K': 'E', 'L': 'I', 'SEMICOLON': 'C',
    'Z': 'V', 'X': 'W', 'C': 'G', 'V': 'M', 'B': 'J', 'N': 'MINUS', 'M': '&mm_pr_col',
    '&mm_cm_sc': 'SQT', '&mm_pr_col': 'Z', '&mm_qm_ex': '&mm_qm_ex',
    'BACKSPACE': 'R', 'DEL': '&mm_bs_del',
}

# Hands Down -> QWERTY
HANDS_DOWN_TO_QWERTY = {v: k for k, v in QWERTY_TO_HANDS_DOWN.items()}

# QWERTY -> Gallium Colstag, the version for column-staggered keyboards
# (https://github.com/GalileoBlues/Gallium)
QWERTY_TO_GALLIUM_COLSTAG = {
    'Q': 'B', 'W': 'L', 'E': 'D', 'R': 'C', 'T': 'V', 'Y': 'J', 'U': 'Y', 'I': 'O', 'O': 'U', 'P': '&mm_cm_sc',
    'A': 'N', 'S': 'R', 'D': 'T', 'F': 'S', 'G': 'G', 'H': 'P', 'J': 'H', 'K': 'A', 'L': 'E', 'SEMICOLON': 'I',
    'Z': 'X', 'X': 'Q', 'C': 'M', 'V': 'W', 'B': 'Z', 'N': 'K', 'M': 'F',
    '&mm_cm_sc': 'SQT', '&mm_pr_col': '&mm_qm_ex', '&mm_qm_ex': '&mm_pr_col',
}

# Gallium Colstag -> QWERTY
GALLIUM_COLSTAG_TO_QWERTY = {v: k for k, v in QWERTY_TO_GALLIUM_COLSTAG.items()}

# QWERTY -> Sturdy (https://oxey.dev/layouts/sturdy)
QWERTY_TO_STURDY = {
    'Q': 'V', 'W': 'M', 'E': 'L', 'R': 'C', 'T': 'P', 'Y': 'X', 'U': 'F', 'I': 'O', 'O': 'U', 'P': 'J',
    'A': 'S', 'S': 'T', 'D': 'R', 'F': 'D', 'G': 'Y', 'H': '&mm_pr_col', 'J': 'N', 'K': 'A', 'L': 'E', 'SEMICOLON': 'I',
    'Z': 'Z', 'X': 'K', 'C': 'Q', 'V': 'G', 'B': 'W', 'N': 'B', 'M': 'H',
    '&mm_cm_sc': 'SQT', '&mm_pr_col': '&mm_qm_ex', '&mm_qm_ex': '&mm_cm_sc',
}

# Sturdy -> QWERTY
STURDY_TO_QWERTY = {v: k for k, v in QWERTY_TO_STURDY.items()}

# Master dictionary keyed by (src, dst)
LAYOUT_MAPS = {
    # Colemak DH
    ("qwerty", "colemak_dh"): QWERTY_TO_COLEMAK_DH,
    ("colemakdh", "qwerty"): COLEMAK_DH_TO_QWERTY,

    # Graphite
    ("qwerty", "graphite"): QWERTY_TO_GRAPHITE,
    ("graphite", "qwerty"): GRAPHITE_TO_QWERTY,

    # Canary Ortho
    ("qwerty", "canary_ortho"): QWERTY_TO_CANARY_ORTHO,
    ("canary_ortho", "qwerty"): CANARY_ORTHO_TO_QWERTY,

    # RSTHD
    ("qwerty", "rsthd"): QWERTY_TO_RSTHD,
    ("rsthd", "qwerty"): RSTHD_TO_QWERTY,

    # Hands Down
    ("qwerty", "hands_down"): QWERTY_TO_HANDS_DOWN,
    ("hands_down", "qwerty"): HANDS_DOWN_TO_QWERTY,

    # Gallium Colstag
    ("qwerty", "gallium_colstag"): QWERTY_TO_GALLIUM_COLSTAG,
    ("gallium_colstag", "qwerty"): GALLIUM_COLSTAG_TO_QWERTY,

    # Sturdy
    ("qwerty", "sturdy"): QWERTY_TO_STURDY,
    ("sturdy", "qwerty"): STURDY_TO_QWERTY,
}
