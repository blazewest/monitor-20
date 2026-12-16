/** @odoo-module **/
import { Component, useProps, t } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

export class CopyToClipboardField extends Component {
    static template = "check_erro.CopyToClipboardField";

    setup() {
        // BẮT BUỘC phải gán vào this.props
        this.props = useProps({
            record: t.object(),
            name: t.string(),
            id: t.string().optional(),
            readonly: t.boolean().optional(),
            options: t.object().optional(),
        });
        this.notification = useService("notification");
    }

    get value() {
        const name = this.props?.name;
        const record = this.props?.record;
        if (!name || !record) {
            return "";
        }
        const val = record.data?.[name];
        return val || "";
    }

    async onCopy() {
        const text = this.value;
        const fieldName = this.props?.name || "unknown";

        console.log("[CopyToClipboardField] copy:", { fieldName, text });

        if (!text) {
            this.notification.add(
                `Không có nội dung để copy (field "${fieldName}" đang rỗng)`,
                { type: "warning" }
            );
            return;
        }

        let copied = false;

        // 1) Clipboard API (HTTPS hoặc localhost)
        if (navigator.clipboard?.writeText && window.isSecureContext) {
            try {
                await navigator.clipboard.writeText(text);
                copied = true;
            } catch (err) {
                console.warn("[CopyToClipboardField] Clipboard API failed:", err);
            }
        }

        // 2) Fallback execCommand
        if (!copied) {
            try {
                const ta = document.createElement("textarea");
                ta.value = text;
                ta.setAttribute("readonly", "");
                ta.style.position = "fixed";
                ta.style.top = "0";
                ta.style.left = "0";
                ta.style.opacity = "0";
                document.body.appendChild(ta);
                ta.focus();
                ta.select();
                ta.setSelectionRange(0, ta.value.length);
                copied = document.execCommand("copy");
                document.body.removeChild(ta);
            } catch (err) {
                console.error("[CopyToClipboardField] Fallback copy failed:", err);
            }
        }

        if (copied) {
            this.notification.add("✅ Đã copy vào clipboard!", { type: "success" });
        } else {
            this.notification.add(
                "❌ Copy thất bại. Hãy chọn URL bằng tay hoặc dùng HTTPS.",
                { type: "danger" }
            );
        }
    }
}

registry.category("fields").add("copy_to_clipboard", {
    component: CopyToClipboardField,
    supportedTypes: ["char"],
});