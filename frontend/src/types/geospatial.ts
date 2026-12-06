export type ProvenanceType = 'measured' | 'documented' | 'inferred' | 'unavailable';

export interface Project {
  id: string;
  name: string;
  description: string | null;
  center_lat: number | null;
  center_lon: number | null;
  created_at: string;
  updated_at: string;
  aoi_count: number;
}

export interface GeoJSONPolygon {
  type: 'Polygon';
  coordinates: number[][][];
}

export interface AOI {
  id: string;
  project_id: string;
  name: string;
  source: string;
  geometry: GeoJSONPolygon;
  area_sqm: number;
  centroid_lat: number;
  centroid_lon: number;
  bbox: {
    west: number;
    south: number;
    east: number;
    north: number;
  };
  notes: string | null;
  created_at: string;
}

export interface GeocodeResult {
  display_name: string;
  latitude: number;
  longitude: number;
  category: string;
  type: string;
  importance?: number;
  bbox?: {
    south: number;
    north: number;
    west: number;
    east: number;
  } | null;
  attribution: string;
}

export interface TwinBuilding {
  id: string;
  label: string;
  source_type: 'fused' | 'cv_detected' | 'osm_documented';
  footprint_lonlat: number[][];
  area_sqm: number;
  perimeter_m: number;
  metric_bounds_m?: {
    width_m: number;
    depth_m: number;
    height_m: number;
    estimated_volume_m3: number;
  };
  ground_elevation_m: number;
  elevation_provenance: ProvenanceType;
  extruded_height_m: number;
  height_provenance: ProvenanceType;
  height_methodology: string;
  levels: number | null;
  roof_shape: string;
  roof_provenance: ProvenanceType;
  confidence: number | null;
  documented_details: {
    wheelchair: string;
    roof_material: string;
    building_use: string;
    address: string;
  };
  roof_visual_metrics: Record<string, any>;
}

export interface AnalysisRun {
  id: string;
  aoi_id: string;
  aoi: {
    id: string;
    name: string;
    area_sqm: number;
    centroid_lat: number;
    centroid_lon: number;
    bbox: { west: number; south: number; east: number; north: number };
    geometry: GeoJSONPolygon;
  } | null;
  imagery: {
    id: string;
    provider: string;
    zoom_level: number;
    tile_count: number;
    tiles_requested?: number;
    tile_coverage_pct?: number;
    resolution_m_per_px: number;
    width_px: number;
    height_px: number;
    crs?: string;
    bounds_wgs84: { west: number; south: number; east: number; north: number };
    acquisition_date?: string;
    acquisition_provenance?: ProvenanceType;
    source_sensor?: string;
    native_resolution_m?: number | null;
    positional_accuracy_m?: number | null;
    georeferencing_verification?: {
      status: string;
      provenance: ProvenanceType;
      raster_crs: string;
      target_crs: string;
      corner_residual_m: number;
    } | null;
    mosaic_preview_url: string;
    attribution: string;
  } | null;
  status: string;
  model_id: string;
  model_variant?: 'pretrained' | 'finetuned';
  execution_backend: string;
  summary_metrics: {
    model_id?: string;
    model_variant?: 'pretrained' | 'finetuned';
    building_coverage_pct: number;
    vegetation_coverage_pct: number;
    vegetation_area_sqm: number;
    cv_detected_count: number;
    osm_documented_count: number;
    fused_building_count: number;
    mean_cv_confidence?: number | null;
    in_situ_evaluation?: {
      status: string;
      provenance: ProvenanceType;
      reference_source?: string;
      iou: number | null;
      dice: number | null;
      precision: number | null;
      recall: number | null;
    };
    chips_processed: number;
    probability_threshold: number;
    dem_elevation: {
      status: string;
      provenance: ProvenanceType;
      source?: string;
      min_elevation_m: number | null;
      max_elevation_m: number | null;
      mean_elevation_m: number | null;
      relief_m?: number | null;
    };
    unavailable_fields: string[];
    attribution: string;
  };
  safety_assessment: {
    policy_compliance: string;
    total_buildings_evaluated: number;
    mapped_roads_count: number;
    documented_entrances_count: number;
    documented_hydrants_count: number;
    evacuation_connectivity_summary: string;
    egress_warnings: string[];
    maintenance_indicators: string[];
    building_assessments: Array<{
      building_label: string;
      egress_status: string;
      nearest_road_name: string;
      nearest_road_distance_m: number | null;
      road_connectivity_provenance: ProvenanceType;
      min_building_separation_m: number | null;
      documented_entrances_count: number;
      accessibility_status: string;
      nearest_fire_hydrant_m: number | null;
      hydrant_provenance: ProvenanceType;
      aerial_visual_maintenance_indicators: string[];
    }>;
    evacuation_links: Array<{
      building_label: string;
      target_road: string;
      distance_m: number;
      geometry: { type: 'LineString'; coordinates: number[][] };
      provenance: ProvenanceType;
    }>;
  };
  reconstruction_3d: {
    reconstruction_mode?: 'footprint_extrusion' | 'lod2_roof_terrain';
    reconstruction_method?: string;
    external_3d_datasets?: {
      lidar_point_cloud: string;
      bim_cad: string;
      multiview_photogrammetry: string;
    };
    aoi_centroid: { lat: number; lon: number };
    utm_epsg?: number;
    reference_ground_elevation_m: number;
    elevation_provenance: ProvenanceType;
    terrain_relief_m?: number | null;
    buildings: TwinBuilding[];
    roads: Array<{
      osm_id: string;
      name: string;
      highway: string;
      geometry: { type: 'LineString'; coordinates: number[][] };
    }>;
    entrances_exits: Array<{
      osm_id: string;
      category: string;
      label: string;
      geometry: { type: 'Point'; coordinates: number[] };
      wheelchair?: string;
    }>;
    accessibility_stairs: Array<{
      osm_id: string;
      category: string;
      label: string;
      geometry: { type: 'Point' | 'LineString'; coordinates: any };
    }>;
    utilities: Array<{
      osm_id: string;
      category: string;
      label: string;
      geometry: { type: 'Point' | 'Polygon'; coordinates: any };
    }>;
    evacuation_links: Array<{
      building_label: string;
      target_road: string;
      distance_m: number;
      geometry: { type: 'LineString'; coordinates: number[][] };
    }>;
    provenance_legend: Record<ProvenanceType, string>;
  };
  llm_report: {
    engine: string;
    model_id?: string;
    executive_summary: string;
    answer?: string;
    key_findings?: string[];
    egress_and_safety?: string[];
    maintenance_observations?: string[];
    data_limitations_and_unavailable?: string[];
  };
  mask_preview_url: string | null;
  probability_preview_url: string | null;
  mesh_download_url: string | null;
  report_urls?: {
    markdown: string;
    html: string;
    json: string;
  } | null;
  created_at: string;
}

export interface UserInfo {
  id: string;
  email: string;
  full_name: string;
  organization: string | null;
  role: 'viewer' | 'analyst' | 'admin';
  is_active: boolean;
}

export interface AuthTokenResponse {
  access_token: string;
  token_type: string;
  expires_in_seconds: number;
  user: UserInfo;
}

export interface AsyncJobStatus {
  job_id: string;
  job_type: string;
  target_id: string;
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
  stage: string;
  progress_pct: number;
  message: string;
  cancel_requested?: boolean;
  retry_count?: number;
  result: any;
  error: string | null;
}

export interface MapLayerState {
  basemap: 'satellite' | 'hybrid' | 'streets';
  terrain3d: boolean;
  buildings3d: boolean;
  buildingColorMode: 'provenance' | 'confidence';
  showSegmentationOverlay: boolean;
  overlayOpacity: number;
  showAois: boolean;
  showDetectedBuildings: boolean;
  showRoads: boolean;
  showEntrancesUtilities: boolean;
  showEvacuationRoutes: boolean;
}
