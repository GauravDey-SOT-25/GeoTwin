from fastapi import APIRouter, Depends, HTTPException
from shapely import wkt as shapely_wkt
from shapely.geometry import Point, mapping, shape
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import ensure_project_access, get_current_user, require_roles
from app.models.spatial import GeographicArea, Project, User
from app.schemas.schemas import AOICreate, AOIOut, AOIUpdate, ProjectCreate, ProjectOut
from app.services.geocoding import compute_polygon_metrics

router = APIRouter(prefix="/api", tags=["projects"])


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
def list_projects(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = select(Project).order_by(Project.updated_at.desc())
    if user.role != "admin":
        q = q.where(Project.user_id == user.id)
    rows = db.execute(q).scalars().all()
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
def create_project(
    payload: ProjectCreate,
    user: User = Depends(require_roles("analyst", "admin")),
    db: Session = Depends(get_db),
):
    clat = payload.center_lat if payload.center_lat is not None else 0.0
    clon = payload.center_lon if payload.center_lon is not None else 0.0
    proj = Project(
        user_id=user.id,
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
def delete_project(
    project_id: str,
    user: User = Depends(require_roles("analyst", "admin")),
    db: Session = Depends(get_db),
):
    proj = ensure_project_access(db, project_id, user, write=True)
    db.delete(proj)
    db.commit()
    return {"deleted": True, "project_id": project_id}


@router.get("/projects/{project_id}/aois", response_model=list[AOIOut])
def list_project_aois(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ensure_project_access(db, project_id, user, write=False)
    areas = db.execute(
        select(GeographicArea).where(GeographicArea.project_id == project_id).order_by(GeographicArea.created_at.desc())
    ).scalars().all()
    return [_area_to_out(a) for a in areas]


@router.post("/aois", response_model=AOIOut)
def create_aoi(
    payload: AOICreate,
    user: User = Depends(require_roles("analyst", "admin")),
    db: Session = Depends(get_db),
):
    ensure_project_access(db, payload.project_id, user, write=True)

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
def update_aoi(
    aoi_id: str,
    payload: AOIUpdate,
    user: User = Depends(require_roles("analyst", "admin")),
    db: Session = Depends(get_db),
):
    area = db.get(GeographicArea, aoi_id)
    if not area:
        raise HTTPException(status_code=404, detail="Geographic area not found")
    ensure_project_access(db, area.project_id, user, write=True)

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
def delete_aoi(
    aoi_id: str,
    user: User = Depends(require_roles("analyst", "admin")),
    db: Session = Depends(get_db),
):
    area = db.get(GeographicArea, aoi_id)
    if not area:
        raise HTTPException(status_code=404, detail="Geographic area not found")
    ensure_project_access(db, area.project_id, user, write=True)
    db.delete(area)
    db.commit()
    return {"deleted": True, "aoi_id": aoi_id}
