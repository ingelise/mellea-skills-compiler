"""Sentinel keys for ``model_options``. Values match Mellea's so options dicts are portable."""


class ModelOption:
    """Namespace of option keys. Unsupported keys are accepted and ignored."""

    TOOLS = '@@@tools@@@'
    TOOL_CHOICE = 'tool_choice'
    MAX_NEW_TOKENS = '@@@max_new_tokens@@@'
    SYSTEM_PROMPT = '@@@system_prompt@@@'
    TEMPERATURE = 'temperature'
    CONTEXT_WINDOW = '@@@context_window@@@'
    THINKING = '@@@thinking@@@'
    SEED = '@@@seed@@@'
    STREAM = '@@@stream@@@'
    STREAM_TIMEOUT = '@@@stream_timeout@@@'
    STOP_SEQUENCES = '@@@stop_sequences@@@'
    LOGITS = '@@@logits@@@'
    RAW_LOGITS = '@@@raw_logits@@@'
