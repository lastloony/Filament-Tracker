import { apiFetch } from './client'

export type Filament = {
  id: number
  brand: string
  material: string
  color: string | null
  color_hex: string | null
  weight_total_g: number
  weight_remaining_g: number
  price: string | null
  currency: string
  price_per_kg: string | null
  rating: number | null
  vendor: string | null
  purchase_date: string | null
  notes: string | null
  created_at: string
  updated_at: string
}

export type FilamentInput = {
  brand: string
  material: string
  color: string
  color_hex: string | null
  weight_total_g: number
  weight_remaining_g: number
  price: string | null
  currency: string
  rating: number | null
  vendor: string | null
  purchase_date: string | null
  notes: string | null
}

export type ListFilamentsParams = {
  brand?: string
  material?: string
  rating_min?: number
  sort?: string
  order?: 'asc' | 'desc'
  limit?: number
  offset?: number
}

type FilamentConsumption = Pick<Filament, 'id' | 'brand' | 'material' | 'color' | 'color_hex' | 'weight_remaining_g' | 'created_at'> & {
  filament_id: number | null
  weight_used_g: number
}

export type FilamentConsumptionPage = {
  items: FilamentConsumption[]
  next_before_id: number | null
}

export function listFilamentConsumption(filamentId?: number, beforeId?: number): Promise<FilamentConsumptionPage> {
  const query = new URLSearchParams()
  if (filamentId !== undefined) query.set('filament_id', String(filamentId))
  if (beforeId !== undefined) query.set('before_id', String(beforeId))
  const qs = query.toString()
  return apiFetch(`/filaments/consumption${qs ? `?${qs}` : ''}`)
}

export function listFilaments(params: ListFilamentsParams = {}): Promise<Filament[]> {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '') query.set(key, String(value))
  }
  const qs = query.toString()
  return apiFetch(`/filaments${qs ? `?${qs}` : ''}`)
}

export function getFilament(id: number): Promise<Filament> {
  return apiFetch(`/filaments/${id}`)
}

export function createFilament(data: FilamentInput): Promise<Filament> {
  return apiFetch('/filaments', { method: 'POST', body: JSON.stringify(data) })
}

export function updateFilament(id: number, data: Partial<FilamentInput>): Promise<Filament> {
  return apiFetch(`/filaments/${id}`, { method: 'PATCH', body: JSON.stringify(data) })
}

export function deleteFilament(id: number): Promise<void> {
  return apiFetch(`/filaments/${id}`, { method: 'DELETE' })
}

export function consumeFilament(id: number, weightUsedG: number): Promise<Filament> {
  return apiFetch(`/filaments/${id}/consume`, {
    method: 'POST', body: JSON.stringify({ weight_used_g: weightUsedG }),
  })
}

export function consumeAllFilament(id: number): Promise<Filament> {
  return apiFetch(`/filaments/${id}/consume-all`, { method: 'POST' })
}
