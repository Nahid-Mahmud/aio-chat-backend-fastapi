ALLOWED_MODELS: frozenset[str] = frozenset({
    "openrouter/free",
})

ALLOWED_REASONING_EFFORTS: frozenset[str] = frozenset({
    "none",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
})

MAX_TEXT_PART_CHARS = 100_000
MAX_IMAGE_DATA_URL_CHARS = 1_500_000
MAX_PDF_DATA_URL_CHARS = 2_850_000
MAX_FILENAME_CHARS = 255
MAX_IMAGES_PER_MESSAGE = 4
MAX_TOTAL_IMAGES_IN_REQUEST = 8
MAX_PDFS_PER_MESSAGE = 1
MAX_TOTAL_PDFS_IN_REQUEST = 1
MAX_TOTAL_ATTACHMENT_CHARS_IN_REQUEST = 5_000_000
