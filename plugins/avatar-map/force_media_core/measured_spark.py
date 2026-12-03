"""The measured Spark table. Copied inside every plugin with force_media_core.

The host loads one plugin folder and does not put a sibling package on sys.path, so avatar-map
reads this copy instead of importing scene_builder. A model and length this table does not name
is not measured. Never a formula, and never a number that was not measured.
"""

# His exact mix, measured 11/04. Literals, not a live binding to the recipe constants: a later
# mix change must not retarget these numbers.
H3_MIX_FINGERPRINT = (
    ("h3-mystic-xxx-v5", 0.5),
    ("h3-better-motion", 0.6),
    ("h3-vbvr-video-reasoning", 0.8),
)

MEASURED_SPARK = {
    ("minimax-h3-i2v", 10, H3_MIX_FINGERPRINT): 162,
    ("minimax-h3-t2v", 10, H3_MIX_FINGERPRINT): 162,
    ("minimax-h3-r2v-balanced", 10, H3_MIX_FINGERPRINT): 101,
}
