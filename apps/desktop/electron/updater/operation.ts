import type { UpdaterApplyResultWire, UpdaterStatusWire, UpdaterStrategy } from './index'

/** Preserve one native selection across check/apply and one owner through handoff. */
export class UpdateOperation {
  private strategy: Promise<UpdaterStrategy | null> | undefined
  private applying: boolean = false

  constructor(private readonly initialize: () => Promise<UpdaterStrategy | null>) {}

  resolve(): Promise<UpdaterStrategy | null> {
    this.strategy ??= this.initialize().catch((error: Error): never => {
      this.strategy = undefined
      throw error
    })

    return this.strategy
  }

  async check(opts: { force?: boolean }, checkout: () => UpdaterStrategy): Promise<UpdaterStatusWire> {
    // A packaged install delegates to the update owner named by its stamp.
    let strategy: UpdaterStrategy | null = null

    try {
      strategy = await this.resolve()

      if (strategy) {
        return await strategy.check(opts)
      }
    } catch (error) {
      return {
        supported: true,
        mechanism: strategy?.mechanism,
        error: 'check-failed',
        message: error instanceof Error ? error.message : String(error),
        fetchedAt: Date.now()
      }
    }

    // Checkout install: dispatch through the strategy layer — one mechanism,
    // one stamp, no direct body path. The flow lives in updater/checkout.ts;
    // this is the only production door to the checkout arms.
    return checkout().check(opts)
  }

  async apply(run: () => Promise<UpdaterApplyResultWire>): Promise<UpdaterApplyResultWire> {
    if (this.applying) {
      throw new Error('An update is already in progress.')
    }

    this.applying = true
    let handedOff: boolean = false

    try {
      const result: UpdaterApplyResultWire = await run()
      handedOff = result.handedOff === true

      return result
    } finally {
      if (!handedOff) {
        this.applying = false
      }
    }
  }
}
