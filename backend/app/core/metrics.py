"""Prometheus metrics. Labels carry only closed vocabularies, never identifiers."""

from prometheus_client import Counter, Gauge, Histogram

INGESTED = Counter("suim_events_ingested_total", "Ingested events by result", ["result"])
JOBS = Counter("suim_jobs_total", "Finished jobs by kind and result", ["kind", "result"])
JOB_SECONDS = Histogram("suim_job_duration_seconds", "Job batch duration", ["kind"])
COLLECT_ATTEMPTS = Counter("suim_collect_attempts_total", "Log read attempts by outcome", ["outcome"])
EXPLANATIONS = Counter("suim_explanations_total", "Explanations by mode and fallback", ["mode", "fallback"])
HTTP_SECONDS = Histogram("suim_http_request_seconds", "API latency", ["method", "route", "status"])
QUEUE_DEPTH = Gauge("suim_queue_depth", "Jobs by state", ["state"])
OLDEST_JOB = Gauge("suim_queue_oldest_seconds", "Age of the oldest due job")
ACTIVE_INCIDENTS = Gauge("suim_active_incidents", "Active incidents by priority", ["priority"])
PAUSED_SOURCES = Gauge("suim_paused_sources", "Sources with paused collection")
