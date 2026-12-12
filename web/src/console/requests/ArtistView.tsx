// The header control: filter the label's console to the songs of one artist.

export function ArtistPicker({
  artists,
  value,
  onChange,
  loading,
}: {
  artists: string[];
  value: string | null;
  onChange: (artist: string | null) => void;
  loading: boolean;
}) {
  // An artist from the address stays selectable before the catalogue arrives.
  const options = value && !artists.includes(value) ? [value, ...artists] : artists;
  return (
    <div className="cn-view">
      <label htmlFor="cn-artist" className="cn-label">
        Filtrează după artist
      </label>
      <span className="cn-select">
        <select id="cn-artist" value={value ?? ""} onChange={(e) => onChange(e.target.value || null)}>
          <option value="">Toți artiștii</option>
          {options.length > 0 && (
            <optgroup label="Artiști">
              {options.map((a) => (
                <option key={a} value={a}>
                  {a}
                </option>
              ))}
            </optgroup>
          )}
        </select>
      </span>
      {loading && !artists.length && (
        <p className="cn-small" role="status">
          Încărcăm artiștii din catalog.
        </p>
      )}
    </div>
  );
}
