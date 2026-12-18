import * as maplibregl from 'maplibre-gl'
import { setWorkerUrl } from 'maplibre-gl'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'

// This module is loaded before RouteMap renders, so Vite's worker URL is
// configured before any MapLibre map can be created.
setWorkerUrl(workerUrl)

export { maplibregl }
