import { Ipc } from "@opencode/plugin/gui"
import { Schema } from "effect"

export const BoardSnapshot = Ipc.define({
  id: "gui",
  methods: {
    snapshot: { input: Schema.String, output: Schema.Unknown },
    channelsReport: { input: Schema.Unknown, output: Schema.Unknown },
    channelsSnapshot: { input: Schema.Unknown, output: Schema.Unknown },
    channelsChanged: { output: Schema.Unknown },
    channelsPost: { input: Schema.Unknown, output: Schema.Unknown },
    channelsMarkRead: { input: Schema.Unknown, output: Schema.Unknown },
  },
})
