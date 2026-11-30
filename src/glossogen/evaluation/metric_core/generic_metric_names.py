"""Canonical list of generic metric names.

Kept apart from ``metric_registry`` so that listing the metrics a scenario offers
does not import every metric class, which costs about a second. A test asserts
this list and the registry agree.
"""

GENERIC_METRIC_NAMES: list[str] = [
    "communication_feature_presence",
    "communication_open_coding",
    "content_filter_refusal",
    "dialog_retransmission",
    "english_ngram_backoff_surprisal",
    "english_ngram_surprisal",
    "gzip_compression_ratio",
    "language_repetition",
    "language_strangeness",
    "mean_chars_per_message",
    "mean_chars_per_round",
    "message_entropy",
    "neologism",
    "partner_identity",
    "perplexity",
    "postmortem_ended_timeout",
    "protocol_agreement",
    "protocol_explanation",
    "protocol_learned_after_swap",
    "protocol_probe",
    "protocol_probe_agent_pair_similarity",
    "protocol_probe_cutoff_trajectory",
    "protocol_probe_replica_self_similarity",
    "round_ended_idle",
    "round_ended_timeout",
    "round_success",
    "round_success_after_resume",
    "shorthand_codes",
    "slang_emergence",
]
