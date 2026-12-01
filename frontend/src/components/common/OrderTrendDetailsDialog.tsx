import { useEffect, useId, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { getOrderTrendDetails, type OrderTrendDetails } from '@/api/accounts'
import { getOrderStatusMeta } from '@/pages/chat-new/orderStatus'
import { formatBeijingDateTime } from '@/utils/date'
import { Pager } from './Pager'

export function OrderTrendDetailsDialog({ orderDate, onClose }: { orderDate: string; onClose: () => void }) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const [query, setQuery] = useState({ page: 1, pageSize: 20 })
  const [details, setDetails] = useState<OrderTrendDetails | null>(null)
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    const dialog = dialogRef.current
    if (dialog && !dialog.open) dialog.showModal()
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setFailed(false)
    getOrderTrendDetails(orderDate, query.page, query.pageSize, controller.signal)
      .then(result => {
        if (!controller.signal.aborted) setDetails(result)
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true)
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [orderDate, query])

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onClose={onClose}
      className="m-auto max-h-[85dvh] w-[calc(100%-2rem)] max-w-4xl overflow-hidden rounded-xl bg-white text-slate-900 shadow-xl backdrop:bg-black/50 dark:bg-slate-800 dark:text-slate-100"
    >
      <div className="flex max-h-[85dvh] flex-col">
        <header className="flex items-start justify-between gap-4 border-b border-slate-200 px-5 py-4 dark:border-slate-700">
          <div>
            <h2 id={titleId} className="text-lg font-semibold">{orderDate} 营收订单</h2>
            {details && (
              <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
                营收合计 <strong className="text-blue-600 dark:text-blue-400">¥{details.amount.toFixed(2)}</strong>
                <span className="ml-3">共 {details.count} 笔订单</span>
              </p>
            )}
          </div>
          <button
            type="button"
            aria-label="关闭营收订单"
            onClick={() => dialogRef.current?.close()}
            className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-700"
          >
            <X className="h-5 w-5" />
          </button>
        </header>

        <div className="min-h-0 overflow-auto" aria-busy={loading}>
          {loading ? (
            <p role="status" className="p-8 text-center text-sm text-slate-500 dark:text-slate-400">正在加载订单…</p>
          ) : failed ? (
            <div className="space-y-3 p-8 text-center text-sm">
              <p role="alert">加载订单失败，请重试。</p>
              <button type="button" className="btn-ios-secondary" onClick={() => setQuery({ ...query })}>重试</button>
            </div>
          ) : details?.orders.length ? (
            <table className="w-full min-w-[560px] text-left text-sm" aria-label="参与营收统计的订单">
              <thead className="bg-slate-50 text-slate-600 dark:bg-slate-900/40 dark:text-slate-300">
                <tr>
                  <th scope="col" className="px-5 py-3">订单号</th>
                  <th scope="col" className="px-3 py-3">闲鱼账号</th>
                  <th scope="col" className="px-3 py-3">下单时间</th>
                  <th scope="col" className="px-3 py-3">状态</th>
                  <th scope="col" className="px-5 py-3 text-right">金额</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-700">
                {details.orders.map(order => (
                  <tr key={order.id}>
                    <td className="px-5 py-3 font-mono">{order.order_no}</td>
                    <td className="px-3 py-3">{order.account || '-'}</td>
                    <td className="whitespace-nowrap px-3 py-3">{formatBeijingDateTime(order.placed_at)}</td>
                    <td className="whitespace-nowrap px-3 py-3">{getOrderStatusMeta(order.status).label}</td>
                    <td className="whitespace-nowrap px-5 py-3 text-right tabular-nums">
                      {order.amount === null ? '-' : `¥${order.amount.toFixed(2)}`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p className="p-8 text-center text-sm text-slate-500 dark:text-slate-400">当天没有参与统计的订单。</p>
          )}
        </div>

        {!failed && details && details.count > 0 && (
          <Pager
            page={details.page}
            pageSize={query.pageSize}
            total={details.count}
            loading={loading}
            onPageChange={page => setQuery({ ...query, page })}
            onPageSizeChange={pageSize => setQuery({ page: 1, pageSize })}
          />
        )}
      </div>
    </dialog>
  )
}
