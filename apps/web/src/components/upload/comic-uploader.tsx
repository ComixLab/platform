"use client";

import { Film } from "lucide-react";
import { ComicButton, ComicCard } from "@/components/ui/comic-primitives";
import { UploadDropzone, UploadProgressBar } from "@/components/upload/upload-dropzone";
import { ErrorAlert, RightsCheckbox, TextField } from "@/components/upload/uploader-fields";
import { useUploader } from "@/components/upload/use-uploader";

function UploaderHeader() {
  return (
    <div className="flex items-center justify-between gap-2">
      <div className="flex items-center gap-2">
        <Film className="h-5 w-5 text-[#e63946]" aria-hidden="true" />
        <h2 className="font-comic text-2xl font-bold text-[#111111]">Create a new comic issue</h2>
      </div>
      <span className="text-xs font-medium text-[#4a4a4a]">Direct R2 multipart</span>
    </div>
  );
}

function TitleFields({
  fields,
  disabled,
}: {
  fields: ReturnType<typeof useUploader>["fields"];
  disabled: boolean;
}) {
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <TextField
        label="Issue title"
        required
        disabled={disabled}
        value={fields.title}
        onChange={fields.setTitle}
        placeholder="Monsoon Chai Chronicles"
      />
      <TextField
        label="Art direction"
        disabled={disabled}
        value={fields.styleNotes}
        onChange={fields.setStyleNotes}
        placeholder="Bold ink linework, halftone shadows"
      />
    </div>
  );
}

export function ComicUploader() {
  const u = useUploader();
  const { fields } = u;
  return (
    <ComicCard className="p-6">
      <UploaderHeader />
      <form onSubmit={u.submit} className="mt-5 space-y-4">
        <TitleFields fields={fields} disabled={u.isBusy} />
        <UploadDropzone file={u.file} disabled={u.isBusy} onSelect={u.selectFile} />
        <RightsCheckbox
          checked={fields.rightsChecked}
          disabled={u.isBusy}
          onChange={fields.setRightsChecked}
        />
        {u.isBusy ? <UploadProgressBar phase={u.phase} progress={u.progress} /> : null}
        {u.errorMessage ? <ErrorAlert message={u.errorMessage} /> : null}
        <div className="flex flex-wrap items-center gap-3 pt-1">
          <ComicButton type="submit" variant="primary" disabled={!u.canSubmit}>
            {u.isBusy ? "Uploading video..." : "Upload and start pipeline"}
          </ComicButton>
          {u.isBusy ? (
            <ComicButton variant="secondary" onClick={u.cancel}>
              Cancel upload
            </ComicButton>
          ) : null}
        </div>
      </form>
    </ComicCard>
  );
}
