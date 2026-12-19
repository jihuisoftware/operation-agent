package org.operations.inbox;

import android.app.Activity;
import android.app.KeyguardManager;
import android.content.Intent;
import android.graphics.Color;
import android.os.Bundle;
import android.os.SystemClock;
import android.text.InputFilter;
import android.text.InputType;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.UUID;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** A user-initiated, foreground-only handoff. Never open a shared URL or persist its text. */
public final class ShareActivity extends Activity {
    private static final Pattern LINK = Pattern.compile(
        "(?:^|\\s)https://www\\.xiaohongshu\\.com/(?:explore|discovery/item)/([A-Za-z0-9_-]{1,80})(?=[?#\\s]|$)");
    static ShareActivity current;
    private LinearLayout form;
    private EditText account, post, comment;
    private TextView status;
    private Button share;
    private String record;
    private long deadline;

    private TextView label(String text, int size) {
        TextView view = new TextView(this);
        view.setTextSize(size);
        view.setTextColor(Color.rgb(23, 48, 59));
        view.setPadding(8, 15, 8, 15);
        view.setText(text);
        form.addView(view);
        return view;
    }

    private EditText field(String hint) {
        EditText input = new EditText(this);
        input.setHint(hint);
        input.setContentDescription(hint);
        input.setSingleLine(true);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        input.setSaveEnabled(false);
        input.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        input.setFilters(new InputFilter[]{new InputFilter.LengthFilter(81)});
        form.addView(input);
        return input;
    }

    private Button button(String name, Runnable click) {
        Button action = new Button(this);
        action.setText(name);
        action.setFilterTouchesWhenObscured(true);
        action.setOnClickListener(v -> click.run());
        form.addView(action);
        return action;
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN);
        ScrollView scroll = new ScrollView(this);
        scroll.setFitsSystemWindows(true);
        scroll.setBackgroundColor(Color.rgb(243, 248, 246));
        form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        form.setPadding(32, 50, 32, 48);
        scroll.addView(form);
        setContentView(scroll);
        label("营运收件", 26);
        label("小红书 · 公开评论", 18);
        label("请核对收件账号和笔记编号。没有评论编号时只登记人工线索。不要填写密码、验证码、私信或分享口令。", 15);
        account = field("收件账号 ID");
        post = field("笔记编号");
        comment = field("评论编号（可选）");
        share = button("允许电脑读取本条线索", this::expose);
        button("停止并清空", this::clear);
        status = label("", 16);
        label("仅在当前页面开放 90 秒。获调试授权的电脑可读取这三个编号。回到后台会停止共享，应用不会上传或回复。", 14);
        receive(getIntent());
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        receive(intent);
    }

    private void receive(Intent intent) {
        clear();
        setIntent(new Intent());
        if (!Intent.ACTION_SEND.equals(intent.getAction()) || !"text/plain".equals(intent.getType())) return;
        String text = intent.getStringExtra(Intent.EXTRA_TEXT);
        if (text != null && text.length() <= 4096) {
            Matcher matches = LINK.matcher(text);
            if (matches.find()) {
                String id = matches.group(1);
                if (!matches.find()) {
                    post.setText(id);
                    status.setText("已提取笔记编号，未保留其他分享内容。请先核对。");
                    return;
                }
            }
        }
        status.setText("未找到唯一的公开笔记长链接。请手动填写编号，不会打开短链接。");
    }

    private boolean ready() {
        return current == this && hasWindowFocus() && !isFinishing()
            && !getSystemService(KeyguardManager.class).isDeviceLocked();
    }

    private void expose() {
        if (!ready() || record != null) return;
        String owner = account.getText().toString().trim();
        String note = post.getText().toString().trim();
        String reply = comment.getText().toString().trim();
        if (!owner.matches("[A-Za-z0-9_-]{1,80}") || !note.matches("[A-Za-z0-9_-]{1,80}") ||
            !reply.matches("[A-Za-z0-9_-]{0,80}")) {
            status.setText("请只填写编号，限 80 个英文字母、数字、下划线或短横线。");
            return;
        }
        record = String.join(".", "v1", UUID.randomUUID().toString(), owner, note, reply);
        deadline = SystemClock.elapsedRealtime() + 90000;
        editable(false);
        status.setText("正在展示本条线索，请到电脑的「连接手机」中接收。");
        status.postDelayed(expire, 90000);
    }

    private void editable(boolean enabled) {
        account.setEnabled(enabled);
        post.setEnabled(enabled);
        comment.setEnabled(enabled);
        share.setEnabled(enabled);
    }

    private final Runnable expire = this::clear;

    private void clear() {
        status.removeCallbacks(expire);
        record = null;
        editable(true);
        account.setText("");
        post.setText("");
        comment.setText("");
        status.setText("未共享");
    }

    String snapshot() {
        return ready() && record != null && SystemClock.elapsedRealtime() < deadline ? record : "closed";
    }

    @Override protected void onResume() {
        super.onResume();
        current = this;
    }

    @Override protected void onPause() {
        if (current == this) current = null;
        clear();
        super.onPause();
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (!focused && record != null) clear();
    }
}
