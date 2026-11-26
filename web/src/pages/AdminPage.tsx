import { useCallback, useEffect, useMemo, useState } from "react";
import { Marker, useMap } from "react-leaflet";
import {
  ArrowLeft,
  Image as ImageIcon,
  ImagePlus,
  LogOut,
  MapPin,
  Plus,
  Search,
  Shield,
  Trash2,
  X,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import { Badge, Button, Spinner } from "../components/ui";
import { Input, Textarea } from "../components/ui/Input";
import { KIND_LABEL, kindLabel, locationPinIcon } from "../components/map/markers";
import { MapClickHandler, MapView } from "../components/map/MapView";
import { useAuth } from "../context/AuthContext";
import {
  adminCreatePlace,
  adminGeocodePlace,
  adminListAreas,
  adminListPlaces,
  adminListWards,
  adminSavePlaceMeta,
  adminSavePlaceSettings,
  adminUploadPlaceImage,
  fetchPlaceSettings,
  fetchPlaceTags,
  fetchPlacesManifest,
  type AdministrativeOption,
  type TagCount,
} from "../lib/api";
import { invalidateImageFilter, refreshImageFilter } from "../hooks/useImageFilter";
import { setCachedPlaceMeta } from "../hooks/usePlaceMeta";
import type { AdminPlaceRow, PlaceMeta, PlacesManifest, Province } from "../lib/types";

const MAX_IMAGES = 8;
const MAX_TAGS = 8;

function FocusMap({ lat, lon, zoom = 16 }: { lat: number; lon: number; zoom?: number }) {
  const map = useMap();
  useEffect(() => {
    map.setView([lat, lon], zoom);
  }, [lat, lon, map, zoom]);
  return null;
}

/** The route is guarded by AdminGuard and every write is gated by the API. */
export function AdminPage() {
  return <AdminDashboard />;
}

function AdminDashboard() {
  const navigate = useNavigate();
  const { user, signOut } = useAuth();
  const [manifest, setManifest] = useState<PlacesManifest | null>(null);
  const [q, setQ] = useState("");
  const [province, setProvince] = useState("");
  const [kind, setKind] = useState("");
  const [tag, setTag] = useState("");
  const [rows, setRows] = useState<AdminPlaceRow[]>([]);
  const [tags, setTags] = useState<TagCount[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [editing, setEditing] = useState<AdminPlaceRow | null>(null);
  const [creating, setCreating] = useState(false);
  const [requireImages, setRequireImages] = useState(false);
  const [settingsReady, setSettingsReady] = useState(false);
  const [savingSettings, setSavingSettings] = useState(false);

  useEffect(() => {
    fetchPlacesManifest()
      .then(setManifest)
      .catch(() => setManifest(null)); // the province filter just stays empty
    fetchPlaceTags()
      .then(setTags)
      .catch(() => {});
    fetchPlaceSettings()
      .then((s) => setRequireImages(s.require_images))
      .catch(() => {}) // the toggle just stays off until a refresh succeeds
      .finally(() => setSettingsReady(true));
  }, []);

  useEffect(() => {
    if (editing) return; // the editor owns the screen; refetch on return
    const timer = setTimeout(() => {
      setLoading(true);
      setError(null);
      adminListPlaces({
        q,
        province: province || undefined,
        kind: kind || undefined,
        tag: tag || undefined,
        limit: 50,
      })
        .then(setRows)
        .catch((err: Error) => setError(err.message))
        .finally(() => setLoading(false));
    }, 300);
    return () => clearTimeout(timer);
  }, [q, province, kind, tag, editing]);

  const handleSaved = useCallback((savedId: string, meta: PlaceMeta) => {
    setCachedPlaceMeta(savedId, meta);
    setRows((prev) => prev.map((r) => (r.id === savedId ? { ...r, meta } : r)));
    setEditing(null);
    setNotice("Đã lưu thông tin địa điểm.");
    window.setTimeout(() => setNotice(null), 3000);
    // A place may carry a brand-new tag - refresh the tag filter options.
    fetchPlaceTags().then(setTags).catch(() => {});
  }, []);

  const provinces = useMemo(
    () => [...(manifest?.provinces ?? [])].sort((a, b) => a.name.localeCompare(b.name, "vi")),
    [manifest]
  );

  /** Optimistic flip: save first would leave the switch lagging; revert on
   *  failure. The planner cache is refreshed so the change applies at once. */
  const toggleRequireImages = useCallback(async () => {
    const next = !requireImages;
    setRequireImages(next);
    setSavingSettings(true);
    try {
      await adminSavePlaceSettings({ require_images: next });
      invalidateImageFilter();
      void refreshImageFilter();
      setNotice(next ? "Đã bật: chỉ dùng địa điểm có ảnh." : "Đã tắt bộ lọc ảnh.");
      window.setTimeout(() => setNotice(null), 3000);
    } catch {
      setRequireImages(!next);
      setError("Không lưu được cài đặt. Hãy thử lại.");
    } finally {
      setSavingSettings(false);
    }
  }, [requireImages]);

  return (
    <div className="flex h-full flex-col">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-blue-100 bg-white px-4 py-3">
        <div className="min-w-0">
          <p className="flex items-center gap-2 text-sm font-bold text-primary-dark"><Shield className="size-4" /> Quản trị VietTravel</p>
          <p className="truncate text-[11px] text-gray-500">{user?.email}</p>
        </div>
        <div className="flex shrink-0 gap-2">
          <Button
            size="sm"
            variant="primary"
            icon={<ArrowLeft className="size-4" />}
            onClick={() => navigate("/")}
            aria-label="Về trang chủ"
          >
            Về trang chủ
          </Button>
          <Button size="sm" variant="ghost" icon={<LogOut className="size-4" />} onClick={() => void signOut().then(() => navigate("/login"))}>Đăng xuất</Button>
        </div>
      </header>

      {editing ? (
        <PlaceEditor row={editing} knownTags={tags.map((t) => t.tag)} onBack={() => setEditing(null)} onSaved={handleSaved} />
      ) : creating ? (
        <LocalPlaceCreator
          provinces={provinces}
          onBack={() => setCreating(false)}
          onCreated={(row) => {
            setCreating(false);
            setRows((prev) => [row, ...prev]);
            setEditing(row);
          }}
        />
      ) : (
        <>
          <div className="flex items-start gap-3 border-b border-blue-100 px-4 py-3">
            <div className="min-w-0 flex-1">
              <p className="flex items-center gap-1.5 text-sm font-semibold text-gray-900">
                <ImageIcon className="size-4 text-primary" /> Chỉ dùng địa điểm có ảnh
              </p>
              <p className="mt-0.5 text-xs text-gray-500">
                Khi bật, bản đồ và phần chọn địa điểm chỉ hiển thị các địa điểm đã có ảnh. Danh sách
                quản trị vẫn hiện tất cả để bạn bổ sung ảnh.
              </p>
            </div>
            <Switch
              checked={requireImages}
              disabled={!settingsReady || savingSettings}
              label="Chỉ dùng địa điểm có ảnh"
              onChange={() => void toggleRequireImages()}
            />
          </div>

          <div className="space-y-2 border-b border-blue-100 px-4 py-3">
            <Button
              fullWidth
              variant="secondary"
              icon={<Plus className="size-4" />}
              onClick={() => setCreating(true)}
            >
              Thêm địa điểm local chưa có trên bản đồ
            </Button>
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-gray-400" />
              <Input
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Tìm địa điểm (không dấu cũng được)..."
                aria-label="Tìm địa điểm"
                className="pl-9"
              />
            </div>
            <div className="flex gap-2">
              <select
                value={province}
                onChange={(e) => setProvince(e.target.value)}
                aria-label="Lọc theo tỉnh"
                className="min-w-0 flex-1 rounded-xl border border-gray-200 bg-white px-2.5 py-2 text-base text-gray-700 outline-none focus:border-primary"
              >
                <option value="">Tất cả tỉnh</option>
                {provinces.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
              <select
                value={kind}
                onChange={(e) => setKind(e.target.value)}
                aria-label="Lọc theo loại"
                className="min-w-0 flex-1 rounded-xl border border-gray-200 bg-white px-2.5 py-2 text-base text-gray-700 outline-none focus:border-primary"
              >
                <option value="">Tất cả loại</option>
                {Object.entries(KIND_LABEL).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </div>
            {tags.length > 0 && (
              <div className="flex gap-1.5 overflow-x-auto pb-0.5">
                <Chip label="Mọi thẻ" active={tag === ""} onClick={() => setTag("")} />
                {tags.map((t) => (
                  <Chip
                    key={t.tag}
                    label={`${t.tag} (${t.count})`}
                    active={tag === t.tag}
                    onClick={() => setTag(t.tag)}
                  />
                ))}
              </div>
            )}
          </div>

          <main className="flex-1 overflow-y-auto pb-20">
            {loading && (
              <div className="flex justify-center py-10">
                <Spinner />
              </div>
            )}
            {error && !loading && (
              <p className="px-4 py-6 text-center text-sm text-red-600">{error}</p>
            )}
            {!loading && !error && rows.length === 0 && (
              <p className="px-4 py-6 text-center text-xs text-gray-400">
                Không có địa điểm nào khớp bộ lọc.
              </p>
            )}
            <ul>
              {rows.map((row) => (
                <li key={row.id}>
                  <button
                    type="button"
                    onClick={() => setEditing(row)}
                    className="flex w-full items-center gap-3 border-b border-gray-50 px-4 py-3
                      text-left transition-colors active:bg-surface"
                  >
                    <Thumbnail row={row} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm font-medium text-gray-900">
                        {row.name}
                      </span>
                      <span className="block truncate text-xs text-gray-400">
                        {kindLabel(row.kind)} · {row.province}
                        {row.address ? ` · ${row.address}` : ""}
                      </span>
                      {(row.meta.tags.length > 0 || row.meta.images.length > 0) && (
                        <span className="mt-1 flex flex-wrap gap-1">
                          {row.meta.tags.slice(0, 3).map((t) => (
                            <Badge key={t} tone="green">
                              {t}
                            </Badge>
                          ))}
                          {row.meta.images.length > 0 && (
                            <Badge>
                              {row.meta.images.length} ảnh
                            </Badge>
                          )}
                        </span>
                      )}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </main>

          {notice && (
            <p role="status" className="bg-green-50 px-4 py-2 text-center text-xs font-medium text-green-700">
              {notice}
            </p>
          )}
        </>
      )}

    </div>
  );
}

function Thumbnail({ row }: { row: AdminPlaceRow }) {
  const src = row.meta.images[0] ?? row.catalog_image;
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [src]);
  if (!src || failed) {
    return (
      <span className="flex size-12 shrink-0 items-center justify-center rounded-xl bg-surface text-gray-400">
        <ImageIcon className="size-5" />
      </span>
    );
  }
  return (
    <img
      src={src}
      alt=""
      className="size-12 shrink-0 rounded-xl object-cover"
      onError={() => setFailed(true)}
    />
  );
}

function Chip({ label, active, onClick }: { label: string; active: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={`shrink-0 whitespace-nowrap rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
        active
          ? "border-primary bg-primary text-white"
          : "border-gray-200 bg-white text-gray-600 hover:border-primary-light hover:text-primary"
      }`}
    >
      {label}
    </button>
  );
}

function Switch({
  checked,
  disabled,
  label,
  onChange,
}: {
  checked: boolean;
  disabled?: boolean;
  label: string;
  onChange: () => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={onChange}
      className={`mt-0.5 flex h-6 w-11 shrink-0 items-center rounded-full p-0.5 transition-colors ${
        checked ? "bg-primary" : "bg-gray-300"
      } ${disabled ? "opacity-50" : ""}`}
    >
      <span
        className={`size-5 rounded-full bg-white shadow transition-transform ${
          checked ? "translate-x-5" : "translate-x-0"
        }`}
      />
    </button>
  );
}

// ------------------------------------------------------------------- editor

function LocalPlaceCreator({
  provinces,
  onBack,
  onCreated,
}: {
  provinces: Province[];
  onBack: () => void;
  onCreated: (row: AdminPlaceRow) => void;
}) {
  const [name, setName] = useState("");
  const [provinceId, setProvinceId] = useState(provinces[0]?.id ?? "");
  const [kind, setKind] = useState("attraction");
  const [areas, setAreas] = useState<AdministrativeOption[]>([]);
  const [areaCode, setAreaCode] = useState("");
  const [wards, setWards] = useState<AdministrativeOption[]>([]);
  const [wardCode, setWardCode] = useState("");
  const [streetAddress, setStreetAddress] = useState("");
  const [loadingAreas, setLoadingAreas] = useState(false);
  const [loadingWards, setLoadingWards] = useState(false);
  const [position, setPosition] = useState<{ lat: number; lon: number } | null>(null);
  const [locatedAddress, setLocatedAddress] = useState("");
  const [description, setDescription] = useState("");
  const [saving, setSaving] = useState(false);
  const [locating, setLocating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const province = provinces.find((item) => item.id === provinceId);
  const area = areas.find((item) => String(item.code) === areaCode);
  const ward = wards.find((item) => String(item.code) === wardCode);
  const fullAddress = [streetAddress.trim(), ward?.name, area?.name, province?.name]
    .filter(Boolean)
    .join(", ");
  const mapCenter: [number, number] = position
    ? [position.lat, position.lon]
    : province?.lat != null && province?.lon != null
      ? [province.lat, province.lon]
      : [16, 107.5];

  useEffect(() => {
    let active = true;
    setAreas([]);
    setAreaCode("");
    setWards([]);
    setWardCode("");
    if (!provinceId) return () => { active = false; };
    setLoadingAreas(true);
    void adminListAreas(provinceId)
      .then((items) => {
        if (active) setAreas(items);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Không tải được quận/huyện.");
      })
      .finally(() => {
        if (active) setLoadingAreas(false);
      });
    return () => { active = false; };
  }, [provinceId]);

  useEffect(() => {
    let active = true;
    setWards([]);
    setWardCode("");
    if (!areaCode) return () => { active = false; };
    setLoadingWards(true);
    void adminListWards(Number(areaCode), provinceId)
      .then((items) => {
        if (active) setWards(items);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Không tải được phường/xã.");
      })
      .finally(() => {
        if (active) setLoadingWards(false);
      });
    return () => { active = false; };
  }, [areaCode, provinceId]);

  const locateAddress = async () => {
    if (!streetAddress.trim() || !provinceId || !area || !ward) {
      setError("Hãy chọn đầy đủ tỉnh, quận/huyện, phường/xã và nhập địa chỉ cụ thể.");
      return;
    }
    setLocating(true);
    setError(null);
    try {
      const result = await adminGeocodePlace({
        address: streetAddress.trim(),
        province_id: provinceId,
        area: area.name,
        ward: ward.name,
      });
      setPosition({ lat: result.lat, lon: result.lon });
      setLocatedAddress(
        result.precision === "exact" || result.precision === "street"
          ? result.display_name
          : `Không khớp chính xác số nhà; đã đặt ghim gần ${result.display_name}. Hãy kéo ghim đến đúng vị trí.`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không tìm được địa chỉ.");
    } finally {
      setLocating(false);
    }
  };

  const create = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!name.trim() || !provinceId || !streetAddress.trim() || !area || !ward || !position) {
      setError("Hãy nhập đầy đủ địa chỉ và xác nhận vị trí trên bản đồ.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const row = await adminCreatePlace({
        name: name.trim(),
        address: fullAddress,
        province_id: provinceId,
        kind,
        lat: position.lat,
        lon: position.lon,
        description: description.trim(),
      });
      onCreated(row);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không tạo được địa điểm.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="flex min-h-0 flex-1 flex-col" onSubmit={(event) => void create(event)}>
      <div className="flex items-center gap-2 border-b border-blue-100 px-3 py-2.5">
        <button type="button" onClick={onBack} aria-label="Quay lại" className="rounded-lg p-1.5 text-gray-500 hover:bg-gray-100">
          <ArrowLeft className="size-4" />
        </button>
        <div>
          <h2 className="text-sm font-semibold text-gray-900">Thêm địa điểm local</h2>
          <p className="text-xs text-gray-400">Quán ăn, khách sạn hoặc điểm tham quan chưa có trong dữ liệu.</p>
        </div>
      </div>
      <main className="flex-1 space-y-4 overflow-y-auto px-4 py-4">
        <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Tên địa điểm" aria-label="Tên địa điểm" required />
        <div className="grid grid-cols-2 gap-2">
          <select value={provinceId} onChange={(e) => { setProvinceId(e.target.value); setPosition(null); setLocatedAddress(""); }} aria-label="Tỉnh thành" className="rounded-xl border border-gray-200 bg-white px-3 py-2.5 text-sm outline-none focus:border-primary" required>
            <option value="">Chọn tỉnh thành</option>
            {provinces.map((province) => <option key={province.id} value={province.id}>{province.name}</option>)}
          </select>
          <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Loại địa điểm" className="rounded-xl border border-gray-200 bg-white px-3 py-2.5 text-sm outline-none focus:border-primary">
            {Object.entries(KIND_LABEL).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </div>
        <div>
          <p className="mb-1.5 text-xs font-medium text-gray-600">Địa chỉ địa điểm</p>
          <div className="mb-2 grid grid-cols-2 gap-2">
            <select
              value={areaCode}
              onChange={(e) => { setAreaCode(e.target.value); setPosition(null); setLocatedAddress(""); }}
              aria-label="Thành phố quận huyện"
              className="rounded-xl border border-gray-200 bg-white px-3 py-2.5 text-sm outline-none focus:border-primary disabled:bg-gray-50"
              disabled={loadingAreas || !provinceId}
              required
            >
              <option value="">{loadingAreas ? "Đang tải..." : "Chọn TP / quận / huyện"}</option>
              {areas.map((item) => <option key={item.code} value={item.code}>{item.name}</option>)}
            </select>
            <select
              value={wardCode}
              onChange={(e) => { setWardCode(e.target.value); setPosition(null); setLocatedAddress(""); }}
              aria-label="Phường xã"
              className="rounded-xl border border-gray-200 bg-white px-3 py-2.5 text-sm outline-none focus:border-primary disabled:bg-gray-50"
              disabled={loadingWards || !areaCode}
              required
            >
              <option value="">{loadingWards ? "Đang tải..." : "Chọn phường / xã"}</option>
              {wards.map((item) => <option key={item.code} value={item.code}>{item.name}</option>)}
            </select>
          </div>
          <div className="flex gap-2">
            <Input value={streetAddress} onChange={(e) => { setStreetAddress(e.target.value); setLocatedAddress(""); }} placeholder="Số nhà, ngõ/ngách, tên đường" aria-label="Địa chỉ cụ thể" required />
            <Button type="button" loading={locating} onClick={() => void locateAddress()} className="shrink-0">
              <Search className="mr-1 size-4" /> Tìm
            </Button>
          </div>
          <p className="mt-1 text-[11px] text-gray-400">Bạn chỉ cần nhập số nhà, ngõ/ngách và tên đường; các đơn vị hành chính được ghép tự động.</p>
        </div>
        <div>
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <p className="text-xs font-medium text-gray-600">Xác nhận vị trí trên bản đồ</p>
            {position && <span className="text-[11px] font-medium text-emerald-600">Đã chọn vị trí</span>}
          </div>
          <div className="h-64 overflow-hidden rounded-xl border border-blue-100">
            <MapView center={mapCenter} zoom={position ? 16 : province ? 10 : 5}>
              <FocusMap lat={mapCenter[0]} lon={mapCenter[1]} zoom={position ? 16 : province ? 10 : 5} />
              <MapClickHandler onPick={(lat, lon) => {
                setPosition({ lat, lon });
                setLocatedAddress("Vị trí được chọn trực tiếp trên bản đồ");
              }} />
              {position && (
                <Marker
                  position={[position.lat, position.lon]}
                  icon={locationPinIcon(name || "Địa điểm mới")}
                  draggable
                  eventHandlers={{
                    dragend: (event) => {
                      const point = event.target.getLatLng();
                      setPosition({ lat: point.lat, lon: point.lng });
                      setLocatedAddress("Vị trí đã được điều chỉnh trên bản đồ");
                    },
                  }}
                />
              )}
            </MapView>
          </div>
          <p className="mt-1.5 text-[11px] text-gray-500">
            {locatedAddress || "Sau khi tìm, hãy bấm trên bản đồ hoặc kéo ghim nếu cần chỉnh lại vị trí."}
          </p>
        </div>
        <Textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={4} maxLength={2000} placeholder="Mô tả ngắn về địa điểm" aria-label="Mô tả địa điểm" />
        {error && <p role="alert" className="text-xs font-medium text-red-600">{error}</p>}
        <p className="rounded-xl bg-blue-50 px-3 py-2 text-xs text-primary-dark">Sau khi tạo, bạn sẽ được chuyển sang màn hình tải ảnh và thêm thẻ.</p>
      </main>
      <div className="flex gap-2 border-t border-blue-100 bg-white px-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-2.5">
        <Button type="button" variant="ghost" fullWidth onClick={onBack}>Hủy</Button>
        <Button type="submit" fullWidth loading={saving}>Tạo địa điểm</Button>
      </div>
    </form>
  );
}

interface PlaceEditorProps {
  row: AdminPlaceRow;
  knownTags: string[];
  onBack: () => void;
  onSaved: (placeId: string, meta: PlaceMeta) => void;
}

function PlaceEditor({ row, knownTags, onBack, onSaved }: PlaceEditorProps) {
  const [description, setDescription] = useState(row.meta.description || row.catalog_description);
  const [images, setImages] = useState<string[]>(row.meta.images);
  const [tags, setTags] = useState<string[]>(row.meta.tags);
  const [imageInput, setImageInput] = useState("");
  const [tagInput, setTagInput] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);

  const addImage = () => {
    const url = imageInput.trim();
    if (!url) return;
    if (!/^https?:\/\//i.test(url)) {
      setError("Ảnh phải là đường link http(s).");
      return;
    }
    if (images.includes(url)) {
      setError("Ảnh này đã có trong danh sách.");
      return;
    }
    if (images.length >= MAX_IMAGES) {
      setError(`Tối đa ${MAX_IMAGES} ảnh cho một địa điểm.`);
      return;
    }
    setError(null);
    setImages((prev) => [...prev, url]);
    setImageInput("");
  };

  const uploadImages = async (files: FileList | null) => {
    if (!files?.length || uploading) return;
    const available = MAX_IMAGES - images.length;
    if (available <= 0) {
      setError(`Tối đa ${MAX_IMAGES} ảnh cho một địa điểm.`);
      return;
    }
    const selected = [...files].slice(0, available);
    setUploading(true);
    setError(null);
    try {
      const uploaded: string[] = [];
      for (const file of selected) {
        uploaded.push(await adminUploadPlaceImage(file));
      }
      setImages((prev) => [...prev, ...uploaded].slice(0, MAX_IMAGES));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không tải được ảnh lên.");
    } finally {
      setUploading(false);
    }
  };

  const addTag = (raw: string) => {
    const value = raw.trim();
    if (!value) return;
    if (tags.some((t) => t.toLowerCase() === value.toLowerCase())) return;
    if (tags.length >= MAX_TAGS) {
      setError(`Tối đa ${MAX_TAGS} thẻ cho một địa điểm.`);
      return;
    }
    setError(null);
    setTags((prev) => [...prev, value]);
    setTagInput("");
  };

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const meta = await adminSavePlaceMeta(row.id, {
        description: description === row.catalog_description ? row.meta.description : description,
        tags,
        images,
      });
      onSaved(row.id, meta);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không lưu được. Hãy thử lại.");
    } finally {
      setSaving(false);
    }
  };

  const tagSuggestions = useMemo(
    () =>
      [...new Set([...knownTags, ...Object.values(KIND_LABEL)])]
        .filter((t) => !tags.some((x) => x.toLowerCase() === t.toLowerCase()))
        .slice(0, 12),
    [knownTags, tags]
  );

  return (
    <>
      <main className="flex-1 overflow-y-auto">
        <div className="flex items-center gap-2 border-b border-blue-100 px-3 py-2.5">
          <button
            type="button"
            onClick={onBack}
            aria-label="Quay lại danh sách"
            className="rounded-lg p-1.5 text-gray-500 hover:bg-gray-100"
          >
            <ArrowLeft className="size-4" />
          </button>
          <div className="min-w-0 flex-1">
            <h2 className="truncate text-sm font-semibold text-gray-900">{row.name}</h2>
            <p className="truncate text-xs text-gray-400">
              {kindLabel(row.kind)} · {row.province}
            </p>
          </div>
        </div>

        <div className="space-y-5 px-4 py-4">
        <section>
          <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-gray-400">
            Ảnh ({images.length}/{MAX_IMAGES})
          </h3>
          <label className={`mb-3 flex cursor-pointer items-center justify-center gap-2 rounded-xl border border-dashed border-primary/40 bg-blue-50 px-3 py-3 text-sm font-medium text-primary hover:bg-blue-100 ${uploading ? "pointer-events-none opacity-60" : ""}`}>
            <ImagePlus className="size-4" />
            {uploading ? "Đang tải ảnh..." : "Chọn ảnh từ máy"}
            <input
              type="file"
              accept="image/jpeg,image/png,image/gif,image/webp"
              multiple
              hidden
              disabled={uploading || images.length >= MAX_IMAGES}
              onChange={(event) => {
                void uploadImages(event.target.files);
                event.target.value = "";
              }}
            />
          </label>
          <p className="mb-2 text-[11px] text-gray-400">JPEG, PNG, GIF hoặc WebP · tối đa 8 MB mỗi ảnh.</p>
          {images.length > 0 && (
            <ul className="mb-2 space-y-2">
              {images.map((url, i) => (
                <li key={url + i} className="flex items-center gap-2.5 rounded-xl border border-gray-100 p-2">
                  <img
                    src={url}
                    alt=""
                    className="size-14 shrink-0 rounded-lg bg-surface object-cover"
                    onError={(e) => {
                      (e.target as HTMLImageElement).style.opacity = "0.25";
                    }}
                  />
                  <span className="min-w-0 flex-1 break-all text-xs text-gray-500">{url}</span>
                  <button
                    type="button"
                    aria-label="Xóa ảnh"
                    onClick={() => setImages((prev) => prev.filter((_, j) => j !== i))}
                    className="shrink-0 rounded-lg p-1.5 text-gray-400 hover:bg-red-50 hover:text-red-600"
                  >
                    <Trash2 className="size-4" />
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="flex gap-2">
            <Input
              value={imageInput}
              onChange={(e) => setImageInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  addImage();
                }
              }}
              placeholder="Dán link ảnh (https://...)"
              aria-label="Link ảnh mới"
              inputMode="url"
            />
            <Button onClick={addImage} icon={<ImagePlus className="size-4" />} aria-label="Thêm ảnh">
              Thêm
            </Button>
          </div>
          <p className="mt-1 text-[11px] text-gray-400">Hoặc dán đường dẫn ảnh công khai.</p>
          {row.catalog_image && !images.includes(row.catalog_image) && (
            <button
              type="button"
              onClick={() => {
                if (images.length < MAX_IMAGES) {
                  setError(null);
                  setImages((prev) => [...prev, row.catalog_image]);
                }
              }}
              className="mt-1.5 text-xs font-medium text-primary underline"
            >
              + Dùng ảnh có sẵn từ dữ liệu bản đồ
            </button>
          )}
        </section>

        <section>
          <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-gray-400">
            Thẻ ({tags.length}/{MAX_TAGS})
          </h3>
          <div className="mb-2 flex flex-wrap gap-1.5">
            {tags.map((t) => (
              <span
                key={t}
                className="inline-flex items-center gap-1 rounded-full bg-primary-light/10 py-1 pl-2.5 pr-1 text-xs font-medium text-primary"
              >
                {t}
                <button
                  type="button"
                  aria-label={`Bỏ thẻ ${t}`}
                  onClick={() => setTags((prev) => prev.filter((x) => x !== t))}
                  className="rounded-full p-0.5 hover:bg-primary/10"
                >
                  <X className="size-3" />
                </button>
              </span>
            ))}
            {tags.length === 0 && <span className="text-xs text-gray-400">Chưa có thẻ nào.</span>}
          </div>
          <div className="flex gap-2">
            <Input
              value={tagInput}
              onChange={(e) => setTagInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  addTag(tagInput);
                }
              }}
              placeholder="Thêm thẻ, ví dụ: Ẩm thực"
              aria-label="Thẻ mới"
            />
            <Button variant="secondary" onClick={() => addTag(tagInput)}>
              Thêm
            </Button>
          </div>
          {tagSuggestions.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {tagSuggestions.map((t) => (
                <button
                  key={t}
                  type="button"
                  onClick={() => addTag(t)}
                  className="rounded-full border border-dashed border-gray-300 px-2.5 py-1 text-xs text-gray-500
                    hover:border-primary hover:text-primary"
                >
                  + {t}
                </button>
              ))}
            </div>
          )}
        </section>

        <section>
          <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-gray-400">
            Mô tả
          </h3>
          <Textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            rows={5}
            maxLength={2000}
            placeholder="Một vài dòng về địa điểm này - du khách sẽ thấy ngay trên bản đồ."
            aria-label="Mô tả địa điểm"
          />
          <p className="mt-1 text-right text-[10px] text-gray-400">{description.length}/2000</p>
        </section>

        <section className="rounded-xl bg-surface/60 p-3 text-xs text-gray-500">
          <p className="flex items-center gap-1.5 font-medium text-gray-600">
            <MapPin className="size-3.5 text-primary" /> Thông tin từ dữ liệu bản đồ
          </p>
          <p className="mt-1">ID: {row.id}</p>
          {row.name_en && <p>Tên tiếng Anh: {row.name_en}</p>}
          <p>
            Tọa độ: {row.lat.toFixed(5)}, {row.lon.toFixed(5)} · Độ phổ biến {row.popularity}
          </p>
        </section>
      </div>
      </main>

      {error && (
        <p role="alert" className="bg-red-50 px-4 py-2 text-center text-xs font-medium text-red-700">
          {error}
        </p>
      )}

      <div className="flex gap-2 border-t border-blue-100 bg-white px-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-2.5">
        <Button variant="ghost" fullWidth onClick={onBack}>
          Hủy
        </Button>
        <Button fullWidth loading={saving} onClick={() => void save()}>
          Lưu thay đổi
        </Button>
      </div>
    </>
  );
}
