import {
  Combobox,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxItem,
  ComboboxList,
} from "@/components/ui/combobox"

export type Option = { uuid: string; label: string }

type Props = {
  label: string
  options: Option[]
  value: string
  disabled?: boolean
  placeholder: string
  empty: string
  onChange: (uuid: string) => void
}

/** Choose an article or a place by typing a part of its name. */
export default function EntryPicker({ label, options, value, disabled, placeholder, empty, onChange }: Props) {
  return (
    <label className="grid content-start gap-1.5 font-medium">
      {label}
      <Combobox<Option>
        items={options}
        value={options.find(({ uuid }) => uuid === value) ?? null}
        onValueChange={(option) => onChange(option?.uuid ?? "")}
        itemToStringValue={({ uuid }) => uuid}
        itemToStringLabel={(option) => option.label}
        isItemEqualToValue={(option, selected) => option.uuid === selected.uuid}
        disabled={disabled}
      >
        <ComboboxInput className="h-9 w-full font-normal" placeholder={placeholder} showClear={value !== ""} />
        <ComboboxContent>
          <ComboboxEmpty>{empty}</ComboboxEmpty>
          <ComboboxList>
            {(option: Option) => <ComboboxItem key={option.uuid} value={option}><span className="min-w-0 break-words">{option.label}</span></ComboboxItem>}
          </ComboboxList>
        </ComboboxContent>
      </Combobox>
    </label>
  )
}
