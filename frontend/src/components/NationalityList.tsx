import { NATIONALITIES } from "../lib/nationalities"

/** The nationality suggestions for an input with list={id}: the nationality
 *  is the value, the country its label, so typing either one finds it. */
export default function NationalityList(props: { id: string }) {
  return (
    <datalist id={props.id}>
      {NATIONALITIES.map(([nationality, country]) => (
        <option key={nationality} value={nationality} label={country} />
      ))}
    </datalist>
  )
}
