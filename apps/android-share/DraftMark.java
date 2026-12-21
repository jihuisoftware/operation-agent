package org.operations.inbox;

import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.function.BooleanSupplier;

/** One optional annotation per foreground preview. Never expose the marked text. */
final class DraftMark {
    private final ScrollView scroll;
    private final TextView status;
    private final LinearLayout panel;
    private final Button confirm;
    private final BooleanSupplier live;
    private int line = -1;
    private String reason, shared;

    DraftMark(LinearLayout parent, ScrollView scroll, TextView status, BooleanSupplier live) {
        this.scroll = scroll;
        this.status = status;
        this.live = live;
        panel = new LinearLayout(parent.getContext());
        panel.setOrientation(LinearLayout.VERTICAL);
        parent.addView(panel);
        LinearLayout options = new LinearLayout(parent.getContext());
        panel.addView(options);
        option(options, "核对事实", "verify");
        option(options, "精简文字", "shorten");
        option(options, "调整语气", "tone");
        confirm = button(panel, "允许电脑接收这条建议");
        confirm.setOnClickListener(v -> {
            if (!live.getAsBoolean() || shared != null || reason == null || line < 0) return;
            shared = line + "." + reason;
            panel.setVisibility(View.GONE);
            status.setText("已开放一条建议，请在原电脑点「接收手机修改建议」。本次不能再改，预览结束时清空。");
        });
        clear();
    }

    private Button button(LinearLayout parent, String text) {
        Button button = new Button(parent.getContext());
        button.setSaveEnabled(false);
        button.setFilterTouchesWhenObscured(true);
        button.setText(text);
        parent.addView(button);
        return button;
    }

    private void option(LinearLayout parent, String text, String code) {
        Button button = button(parent, text);
        button.setLayoutParams(new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1));
        button.setOnClickListener(v -> {
            if (!live.getAsBoolean() || shared != null || line < 0) return;
            reason = code;
            status.setText(target() + " · " + text + "。仅共享本次预览编号、摘要、位置和建议类型，不会批准或发布。");
            confirm.setVisibility(View.VISIBLE);
        });
    }

    private String target() {
        return line == 0 ? "标题" : "正文第 " + line + " 行";
    }

    void selectLine(String body, int offset) {
        int start = body.lastIndexOf('\n', offset - 1) + 1;
        int end = body.indexOf('\n', offset);
        if (body.substring(start, end < 0 ? body.length() : end).trim().isEmpty()) return;
        int number = 1;
        for (int i = 0; i < start; i++) if (body.charAt(i) == '\n') number++;
        select(number);
    }

    void select(int number) {
        if (!live.getAsBoolean() || shared != null) return;
        line = number;
        reason = null;
        status.setText(target() + " · 选择一项建议。可重新点选其他位置。");
        panel.setVisibility(View.VISIBLE);
        confirm.setVisibility(View.GONE);
        scroll.post(() -> scroll.scrollTo(0, 0));
    }

    String shared() { return shared; }

    void clear() {
        line = -1;
        shared = null;
        reason = null;
        panel.setVisibility(View.GONE);
    }
}
