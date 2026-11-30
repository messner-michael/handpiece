import pandas as pd
import numpy as np

# ==========================================
# CONFIGURATION
# ==========================================

INPUT_FILE = r"C:\MGST\master\semester3-4\Student Project\TLV493D_handpiece\data\corrected_opt_validation-120s.csv"
OUTPUT_FILE = r"C:\MGST\master\semester3-4\Student Project\TLV493D_handpiece\data\value_corrected_opt_validation-120s.csv"

COLUMNS_TO_INTERPOLATE = [19, 20, 21]

# ==========================================
# LOAD CSV
# ==========================================

df = pd.read_csv(INPUT_FILE)

# ==========================================
# INTERPOLATE MISSING VALUES
# ==========================================

for col_idx in COLUMNS_TO_INTERPOLATE:

    col = df.columns[col_idx]

    # Replace zeros with NaN
    df[col] = df[col].replace(0, np.nan)

    # Linear interpolation between valid values
    df[col] = df[col].interpolate(
        method='linear',
        limit_area='inside'
    )

# ==========================================
# SAVE RESULT
# ==========================================

df.to_csv(OUTPUT_FILE, index=False)

print(f"Interpolation complete!")
print(f"Saved to: {OUTPUT_FILE}")