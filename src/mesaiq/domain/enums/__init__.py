"""Domain-level enumerations."""

from enum import StrEnum


class ImportJobStatus(StrEnum):
    """Lifecycle status of an ImportJob."""

    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class AnalysisStatus(StrEnum):
    """Lifecycle status of a ReviewAnalysis attempt."""

    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class Sentiment(StrEnum):
    """Sentiment polarity of a review or of one of its aspects."""

    POSITIVE = "positive"
    NEUTRAL = "neutral"
    NEGATIVE = "negative"


class AspectCategory(StrEnum):
    """Closed catalogue of aspects extracted from reviews."""

    FOOD_QUALITY = "food_quality"
    DELIVERY = "delivery"
    PACKAGING = "packaging"
    CUSTOMER_SERVICE = "customer_service"
    PRICE_VALUE = "price_value"
    OTHER = "other"
