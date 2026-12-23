"""FastAPI routes for the Central Agent Orchestrator."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..schemas import (
    OrchestratorAdvanceIn,
    OrchestratorCriteriaIn,
    OrchestratorDiscoverIn,
    OrchestratorMatchIn,
    OrchestratorMissionIn,
    OrchestratorResearchIn,
    OrchestratorReviewIn,
    OrchestratorStateOut,
)
from ..services import orchestrator

router = APIRouter(prefix="/api/orchestrator", tags=["orchestrator"])


@router.get("/state", response_model=OrchestratorStateOut)
def get_state(
    workflow_id: str | None = Query(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$"),
    trial_id: str | None = Query(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$"),
    patient_id: str | None = Query(default=None, pattern=r"^[A-Za-z0-9_-]{1,20}$"),
    research_query: str | None = Query(default=None, max_length=300),
    db: Session = Depends(get_db),
):
    return orchestrator.reconstruct_state(
        db,
        workflow_id=workflow_id,
        trial_id=trial_id,
        patient_id=patient_id,
        research_query=research_query,
    )


@router.post("/discover", response_model=OrchestratorStateOut)
def discover(body: OrchestratorDiscoverIn, db: Session = Depends(get_db)):
    return orchestrator.run_discovery(db, body)


@router.post("/criteria", response_model=OrchestratorStateOut)
def extract_criteria(body: OrchestratorCriteriaIn, db: Session = Depends(get_db)):
    return orchestrator.run_criteria(db, body)


@router.post("/match", response_model=OrchestratorStateOut)
def run_matching(body: OrchestratorMatchIn, db: Session = Depends(get_db)):
    return orchestrator.run_matching_stage(db, body)


@router.post("/research", response_model=OrchestratorStateOut)
def run_research(body: OrchestratorResearchIn, db: Session = Depends(get_db)):
    return orchestrator.run_research_stage(db, body)


@router.post("/advance", response_model=OrchestratorStateOut)
def advance(body: OrchestratorAdvanceIn, db: Session = Depends(get_db)):
    return orchestrator.advance_workflow(db, body)


@router.post("/review", response_model=OrchestratorStateOut)
def submit_review(body: OrchestratorReviewIn, db: Session = Depends(get_db)):
    return orchestrator.run_review_stage(db, body)


@router.post("/run-mission", response_model=OrchestratorStateOut)
def run_mission(body: OrchestratorMissionIn, db: Session = Depends(get_db)):
    return orchestrator.run_mission(db, body)
