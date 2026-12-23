"""FAA d-TPP Airport Diagram (APD) fetcher, PDF vector stream walker, and zero-OCR georeferencer."""

DTPP_CACHE_DIR = "data/dtpp"
DTPP_GEOREF_PATH = "data/dtpp_georef.json"
DTPP_MANIFEST_NAME = "apd_manifest.json"
DTPP_METAFILE_NAME = "d-TPP_Metafile.xml"
DTPP_HOTSPOT_PDF_NAME = "all_hotspot.pdf"
DTPP_PDFS_DIRNAME = "pdfs"

# Canonical FAA vector RGB colors on civil Airport Diagrams (0..1 float).
RGB_BLACK = (0.0, 0.0, 0.0)
RGB_PAVEMENT_GRAY = (0.812, 0.812, 0.812)
RGB_HOTSPOT_AMBER = (0.584, 0.318, 0.004)
