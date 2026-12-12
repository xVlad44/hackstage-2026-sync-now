// The header control: see the console as the label or as one artist. A view, not a sign-in.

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
        Vezi consola ca
      </label>
      <span className="cn-select">
        <select
          id="cn-artist"
          value={value ?? ""}
          onChange={(e) => onChange(e.target.value || null)}
          aria-describedby="cn-artist-note"
        >
          <option value="">Casă de discuri</option>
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
      <p id="cn-artist-note" className="cn-small">
        {loading && !artists.length ? "Încărcăm artiștii din catalog. " : ""}O vedere filtrată, nu o autentificare.
      </p>
    </div>
  );
}
