// Every console section takes the artist filter: null means the whole label.
// One owner (the lead): sections import this and do not edit it.
export interface SectionProps {
  artist: string | null
}
