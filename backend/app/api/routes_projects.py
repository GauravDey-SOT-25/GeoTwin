from fastapi import APIRouter, Depends, HTTPException
from shapely import wkt as shapely_wkt
from shapely.geometry import Point, mapping, shape
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.spatial import GeographicArea, Project, User
from app.schemas.schemas import AOICreate, AOIOut, AOIUpdate, ProjectCreate, ProjectOut
from app.services.geocoding import compute_polygon_metrics

router = APIRouter(prefix="/api", tags=["projects"])

DEFAULT_USER_ID = "00000000-0000-0000-0000-000000000001"


def _area_to_out(area: GeographicArea) -> AOIOut:
    geom_dict = mapping(shapely_wkt.loads(area.boundary))
    return AOIOut(
        id=area.id,
        project_id=area.project_id,
        name=area.name,
        source=area.source,
        geometry=geom_dict,
        area_sqm=area.area_sqm,
        centroid_lat=area.centroid_lat,
        centroid_lon=area.centroid_lon,
        bbox=area.bbox_json,
        notes=area.notes,
        created_at=area.created_at,
    )


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(db: Session = Depends(get_db)):
    rows = db.execute(select(Project).order_by(Project.updated_at.desc())).scalars().all()
    counts = dict(
        db.execute(select(GeographicArea.project_id, func.count(GeographicArea.id)).group_by(GeographicArea.project_id)).all()
    )
    return [
        ProjectOut(
            id=p.id,
            name=p.name,
            description=p.description,
            center_lat=p.center_lat,
            center_lon=p.center_lon,
            created_at=p.created_at,
            updated_at=p.updated_at,
            aoi_count=int(counts.get(p.id, 0)),
        )
        for p in rows
    ]


@router.post("/projects", response_model=ProjectOut)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)):
    if not db.get(User, DEFAULT_USER_ID):
        db.add(
            User(
                id=DEFAULT_USER_ID,
                email="analyst@geotwin.local",
                full_name="Default Geospatial Analyst",
                organization="GeoTwin Research Workspace",
                role="analyst",
            )
        )
        db.flush()

    clat = payload.center_lat if payload.center_lat is not None else 0.0
    clon = payload.center_lon if payload.center_lon is not None else 0.0
    proj = Project(
        user_id=DEFAULT_USER_ID,
        name=payload.name.strip(),
        description=payload.description,
        center_point=Point(clon, clat).wkt,
        center_lat=clat,
        center_lon=clon,
    )
    db.add(proj)
    db.commit()
    db.refresh(proj)
    return ProjectOut(
        id=proj.id,
        name=proj.name,
        description=proj.description,
        center_lat=proj.center_lat,
        center_lon=proj.center_lon,
        created_at=proj.created_at,
        updated_at=proj.updated_at,
        aoi_count=0,
    )


@router.delete("/projects/{project_id}")
def delete_project(project_id: str, db: Session = Depends(get_db)):
    proj = db.get(Project, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    db.delete(proj)
    db.commit()
    return {"deleted": True, "project_id": project_id}


@router.get("/projects/{project_id}/aois", response_model=list[AOIOut])
def list_project_aois(project_id: str, db: Session = Depends(get_db)):
    proj = db.get(Project, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    areas = db.execute(
        select(GeographicArea).where(GeographicArea.project_id == project_id).order_by(GeographicArea.created_at.desc())
    ).scalars().all()
    return [_area_to_out(a) for a in areas]


@router.post("/aois", response_model=AOIOut)
def create_aoi(payload: AOICreate, db: Session = Depends(get_db)):
    proj = db.get(Project, payload.project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    geom_dict = payload.geometry.model_dump()
    metrics = compute_polygon_metrics(geom_dict)
    poly = shape(geom_dict)
    if not poly.is_valid:
        poly = poly.buffer(0)

    area = GeographicArea(
        project_id=payload.project_id,
        name=payload.name.strip(),
        source=payload.source,
        boundary=poly.wkt,
        centroid_point=Point(metrics["centroid_lon"], metrics["centroid_lat"]).wkt,
        area_sqm=metrics["area_sqm"],
        centroid_lat=metrics["centroid_lat"],
        centroid_lon=metrics["centroid_lon"],
        bbox_json=metrics["bbox"],
        notes=payload.notes,
    )
    db.add(area)
    db.commit()
    db.refresh(area)
    return _area_to_out(area)


@router.patch("/aois/{aoi_id}", response_model=AOIOut)
def update_aoi(aoi_id: str, payload: AOIUpdate, db: Session = Depends(get_db)):
    area = db.get(GeographicArea, aoi_id)
    if not area:
        raise HTTPException(status_code=404, detail="Geographic area not found")

    if payload.name is not None:
        area.name = payload.name.strip()
    if payload.notes is not None:
        area.notes = payload.notes
    if payload.geometry is not None:
        geom_dict = payload.geometry.model_dump()
        metrics = compute_polygon_metrics(geom_dict)
        poly = shape(geom_dict)
        if not poly.is_valid:
            poly = poly.buffer(0)
        area.boundary = poly.wkt
        area.centroid_point = Point(metrics["centroid_lon"], metrics["centroid_lat"]).wkt
        area.area_sqm = metrics["area_sqm"]
        area.centroid_lat = metrics["centroid_lat"]
        area.centroid_lon = metrics["centroid_lon"]
        area.bbox_json = metrics["bbox"]

    db.commit()
    db.refresh(area)
    return _area_to_out(area)


@router.delete("/aois/{aoi_id}")
def delete_aoi(aoi_id: str, db: Session = Depends(get_db)):
    area = db.get(GeographicArea, aoi_id)
    if not area:
        raise HTTPException(status_code=404, detail="Geographic area not found")
    db.delete(area)
    db.commit()
    return {"deleted": True, "aoi_id": aoi_id}
