import { useRef, useState, type DragEvent } from 'react'
import { Loader2, Trash2, Upload } from 'lucide-react'
import { useUIStore } from '@/store/uiStore'

const MAX_IMAGES = 9
const MAX_IMAGE_SIZE = 5 * 1024 * 1024
const IMAGE_MIME_TYPES: Record<string, string> = {
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  png: 'image/png',
  gif: 'image/gif',
  webp: 'image/webp',
  bmp: 'image/bmp',
}

interface ProductImageUploaderProps {
  images: string[]
  uploading: boolean
  disabled?: boolean
  onUpload: (files: File[]) => Promise<void>
  onRemove: (index: number) => void
}

function normalizeImage(file: File): File {
  if (file.type && file.type !== 'application/octet-stream') return file
  const extension = /\.([a-z]+)$/i.exec(file.name)?.[1]?.toLowerCase()
  const type = extension && IMAGE_MIME_TYPES[extension]
  return type ? new File([file], file.name, { type, lastModified: file.lastModified }) : file
}

export function ProductImageUploader({ images, uploading, disabled, onUpload, onRemove }: ProductImageUploaderProps) {
  const { addToast } = useUIStore()
  const inputRef = useRef<HTMLInputElement>(null)
  const dragDepth = useRef(0)
  const uploadInProgress = useRef(false)
  const [dragging, setDragging] = useState(false)
  const busy = uploading || disabled
  const atLimit = images.length >= MAX_IMAGES

  const upload = async (files: File[]) => {
    if (!files.length || busy || uploadInProgress.current) return
    const normalized = files.map(normalizeImage)
    if (normalized.some((file) => !file.size || !file.type.startsWith('image/'))) {
      addToast({ type: 'warning', message: '只支持上传图片文件' })
      return
    }
    if (images.length + normalized.length > MAX_IMAGES) {
      addToast({ type: 'warning', message: '最多上传9张图片' })
      return
    }
    if (normalized.some((file) => file.size > MAX_IMAGE_SIZE)) {
      addToast({ type: 'warning', message: '单张图片不能超过5MB' })
      return
    }
    uploadInProgress.current = true
    try {
      await onUpload(normalized)
    } finally {
      uploadInProgress.current = false
    }
  }

  const handleDragEnter = (event: DragEvent<HTMLDivElement>) => {
    if (!event.dataTransfer.types.includes('Files')) return
    event.preventDefault()
    dragDepth.current += 1
    setDragging(true)
  }

  const handleDragOver = (event: DragEvent<HTMLDivElement>) => {
    if (!event.dataTransfer.types.includes('Files')) return
    event.preventDefault()
    event.dataTransfer.dropEffect = busy || atLimit ? 'none' : 'copy'
  }

  const handleDragLeave = () => {
    if (dragDepth.current === 0) return
    dragDepth.current -= 1
    if (dragDepth.current === 0) setDragging(false)
  }

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    const files = Array.from(event.dataTransfer.files)
    if (!files.length && !event.dataTransfer.types.includes('Files')) return
    event.preventDefault()
    dragDepth.current = 0
    setDragging(false)
    void upload(files)
  }

  return (
    <div
      role="group"
      aria-label="商品图片上传区域"
      className={`rounded-lg ${dragging && !busy && !atLimit ? 'bg-blue-50 ring-2 ring-blue-400 dark:bg-blue-950/40' : ''}`}
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
    >
      <div className="flex flex-wrap items-center gap-2">
        {images.map((url, index) => (
          <div key={`${url}-${index}`} className="group relative h-20 w-20 overflow-hidden rounded-lg border border-slate-200 dark:border-slate-600">
            <img src={url} alt="" draggable={false} className="h-full w-full object-cover" />
            {index === 0 && <span className="absolute inset-x-0 bottom-0 bg-blue-500/80 py-0.5 text-center text-[10px] text-white">首图</span>}
            <button type="button" title="移除图片" onClick={() => onRemove(index)} className="absolute right-0.5 top-0.5 rounded bg-black/60 p-0.5 text-white opacity-0 transition-opacity group-hover:opacity-100 hover:bg-red-500 focus-visible:opacity-100">
              <Trash2 className="h-3 w-3" />
            </button>
          </div>
        ))}
        {!atLimit && (
          <>
            <button type="button" onClick={() => inputRef.current?.click()} disabled={busy} className="flex h-20 w-20 flex-col items-center justify-center rounded-lg border-2 border-dashed border-slate-300 text-slate-400 transition-colors hover:border-blue-400 hover:text-blue-500 disabled:opacity-50 dark:border-slate-600">
              {uploading ? <Loader2 className="h-5 w-5 animate-spin" /> : <Upload className="h-5 w-5" />}
              <span className="mt-1 text-xs">{uploading ? '上传中' : '添加图片'}</span>
            </button>
            <p className="text-xs text-slate-500 dark:text-slate-400">可直接从电脑拖入图片</p>
          </>
        )}
      </div>
      <input ref={inputRef} type="file" accept="image/*" multiple hidden disabled={busy || atLimit} onChange={(event) => {
        const files = Array.from(event.currentTarget.files || [])
        event.currentTarget.value = ''
        void upload(files)
      }} />
    </div>
  )
}
