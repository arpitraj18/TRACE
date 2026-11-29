"""Import every model so `Base.metadata` knows about all tables."""
from app.models.entities import (  # noqa: F401
    Anomaly,
    Conversation,
    Deployment,
    DocumentChunk,
    Incident,
    IncidentService,
    InvestigationReport,
    LogRecord,
    Message,
    RootCausePrediction,
    Runbook,
    Service,
    SimulationRun,
    TelemetryRecord,
    TraceSpan,
)
