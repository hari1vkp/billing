import { useRef, useState } from 'react';
import { ImagePlus, X } from 'lucide-react';
import './onboarding.css';

const imageTypes = ['image/png', 'image/jpeg', 'image/webp'];

async function previewLogo(file: File) {
  if (!imageTypes.includes(file.type) || file.size > 2 * 1024 * 1024) {
    throw new Error('Choose a PNG, JPEG or WebP image under 2 MB.');
  }
  const image = await createImageBitmap(file);
  try {
    if (image.width * image.height > 4_000_000) throw new Error('Choose an image with no more than 4 million pixels.');
    const scale = Math.min(1, 384 / Math.max(image.width, image.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(image.width * scale));
    canvas.height = Math.max(1, Math.round(image.height * scale));
    const context = canvas.getContext('2d');
    if (!context) throw new Error('Could not preview the logo.');
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL('image/webp', 0.85);
  } finally {
    image.close();
  }
}

export function LogoUpload({ logo, onChange, onBusy, disabled }: {
  logo: string; onChange: (logo: string) => void; onBusy: (busy: boolean) => void; disabled?: boolean;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState('');

  async function select(file?: File) {
    if (!file || disabled) return;
    setError('');
    onBusy(true);
    try {
      onChange(await previewLogo(file));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not open this image.');
    } finally {
      onBusy(false);
      if (input.current) input.current.value = '';
    }
  }

  return (
    <div className="onb-field">
      <span className="onb-field-label" id="setup-logo-label">Business logo <span>(optional)</span></span>
      <div className={`onb-upload${dragging ? ' is-dragging' : ''}`}
        onDragOver={(event) => { event.preventDefault(); if (!disabled) setDragging(true); }}
        onDragLeave={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node)) setDragging(false);
        }}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          void select(event.dataTransfer.files[0]);
        }}
      >
        {logo ? <img src={logo} alt="Business logo preview" /> : <ImagePlus size={24} aria-hidden="true" />}
        <div>
          <button type="button" className="onb-link" aria-describedby="setup-logo-note"
            disabled={disabled} onClick={() => input.current?.click()}>
            {logo ? 'Replace logo' : 'Choose an image'}
          </button>
          <p id="setup-logo-note" className="onb-hint">Or drop a PNG, JPEG or WebP here. Up to 2 MB.</p>
        </div>
        <input type="file" aria-label="Choose business logo" disabled={disabled} hidden ref={input} accept={imageTypes.join(',')}
          onChange={(event) => void select(event.target.files?.[0])} />
        {logo && <button type="button" className="icon-btn onb-upload__remove" aria-label="Remove logo"
          disabled={disabled} onClick={() => { setError(''); onChange(''); }}><X size={18} aria-hidden="true" /></button>}
      </div>
      {error && <p role="alert" className="onb-field-error">{error}</p>}
    </div>
  );
}
