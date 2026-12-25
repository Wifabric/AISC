<script setup lang="ts">
import { useI18n } from "vue-i18n";
import type { CapabilityReport } from "../types";

defineProps<{ report: CapabilityReport | null; allowSwitch?: boolean }>();
defineEmits<{ bundled: []; pick: [] }>();
const { t } = useI18n();
</script>

<template>
  <details v-if="report?.source" :open="!report.required_ok || !!report.restricted?.length" class="cli-diagnosis">
    <summary>
      CLI {{ report.version_info?.cli_version || "?" }} ·
      {{ report.source === "saved" ? t("cliSource.saved") : report.source === "explicit" ? t("cliSource.explicit") : t("cliSource.sidecar") }}
      · Serve {{ report.serve_protocol ?? "?" }} ·
      {{ report.resources === "matched" ? t("cliSource.matched") : report.resources === "mismatch" ? t("cliSource.mismatch") : t("cliSource.unchecked") }}
    </summary>
    <div>{{ report.path }}</div>
    <div v-if="report.capabilities">
      {{ t("cliSource.capabilities") }}
      <div v-for="(value, key) in report.capabilities" :key="key">{{ key }} · {{ value }}</div>
    </div>
    <template v-if="allowSwitch">
      <p v-if="report.source === 'explicit'">{{ t("cliSource.restart") }}</p>
      <template v-else>
        <button v-if="report.source === 'saved'" class="ui-button" data-testid="use-bundled-cli" @click="$emit('bundled')">
          {{ t("cliSource.switch") }}
        </button>
        <button class="ui-button" @click="$emit('pick')">{{ t("app.blocked.pickCli") }}</button>
      </template>
    </template>
  </details>
</template>

<style scoped>
.cli-diagnosis {
  overflow-wrap: anywhere;
  max-height: 30vh;
  overflow: auto;
}
summary { cursor: pointer; }
</style>
