import { XCircle } from "lucide-react";

const TEXT_INPUT =
  "mt-1.5 w-full rounded-lg border border-[#111111]/30 bg-white px-3 py-2.5 text-sm text-[#111111]";

export function TextField({
  label,
  value,
  onChange,
  placeholder,
  disabled,
  required,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  disabled: boolean;
  required?: boolean;
}) {
  return (
    <label className="block text-xs font-semibold text-[#111111]">
      {label}
      <input
        type="text"
        required={required}
        disabled={disabled}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        className={TEXT_INPUT}
      />
    </label>
  );
}

export function RightsCheckbox({
  checked,
  disabled,
  onChange,
}: {
  checked: boolean;
  disabled: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-[#111111]/20 bg-[#f4efe4]/80 p-3.5 text-xs leading-relaxed text-[#111111]">
      <input
        type="checkbox"
        checked={checked}
        required
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        className="mt-0.5 h-4 w-4 accent-[#e63946]"
      />
      <span>
        I confirm that I own or hold permission to upload and convert this video into a comic
        publication (Rights Attestation v1).
      </span>
    </label>
  );
}

export function ErrorAlert({ message }: { message: string }) {
  return (
    <p
      role="alert"
      className="flex items-center gap-2 rounded-lg border border-[#e63946] bg-[#fee2e2] px-3.5 py-2.5 text-xs font-semibold text-[#991b1b]"
    >
      <XCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
      <span>{message}</span>
    </p>
  );
}
