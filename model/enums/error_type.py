from enum import StrEnum


class ErrorType(StrEnum):
    READ_DATA_ERROR = "read_data_error"
    SAVE_DATA_ERROR = "save_data_error"
    DATA_COMPARISON_ERROR = "data_comparison_error"