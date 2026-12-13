import { Ipc } from "@opencode/plugin/gui"
import { Schema } from "effect"

export const BoardSnapshot = Ipc.define({
  id: "gui",
  methods: {
    snapshot: { input: Schema.String, output: Schema.Unknown },
  },
})
