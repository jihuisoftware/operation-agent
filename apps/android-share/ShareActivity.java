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
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.text.Normalizer;
import java.util.Locale;
import java.util.UUID;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** A user-initiated, foreground-only handoff. Never open a shared URL or persist its text. */
public final class ShareActivity extends Activity {
    private static final Pattern LINK = Pattern.compile(
        "(?:^|\\s)https://www\\.xiaohongshu\\.com/(?:explore|discovery/item)/([A-Za-z0-9_-]{1,80})(?=[?#\\s]|$)");
    private static final String LOCALE = "(?:(?:zh|zh-CN|zh-TW|zh-Hans|zh-Hant|ja|ja-JP|ko|ko-KR|en|en-US|en-GB|fr|de|es|pt|pt-BR|it)/)?";
    private static final String SITE = "(?:(?:community|forum|blog|library|resources|help-center|knowledge-base)/)?";
    private static final String TYPE = "(?:article|post|item|note|story|docs|p)";
    private static final String COLLECTION = "(?:articles|posts|notes|stories|docs|guides|topics|questions|discussions|tutorials)";
    private static final Pattern LEGACY = Pattern.compile(LOCALE + TYPE);
    private static final Pattern ARTICLE = Pattern.compile(
        "(https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63})"
        + "/(" + LOCALE + SITE + "(?:" + TYPE + "|" + COLLECTION + "))/"
        + "(?!(?i:search|find|results|new|create|edit|delete|publish|submit|reply|login|logout|register|pay|checkout|settings|messages)/?$)"
        + "[A-Za-z0-9_-]{1,80}/?");
    static ShareActivity current;
    private LinearLayout form;
    private EditText account, post, comment, sent;
    private Button compare;
    private boolean checking;
    private TextView status, heading, help, privacy;
    private String article;
    private SharedCounts counts;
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
        heading = label("", 18);
        help = label("", 15);
        help.setSaveEnabled(false);
        account = field("收件账号 ID");
        post = field("笔记编号");
        comment = field("评论编号（可选）");
        compare = button("核对我已发出的回复", () -> {
            if (!ready() || record != null) return;
            checking = true;
            showMode();
            status.setText("请填原评论编号和已发出的公开回复。停止并清空可退出。");
        });
        sent = field("已发出的公开回复");
        sent.setSingleLine(false);
        sent.setMaxLines(3);
        sent.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        sent.setFilters(new InputFilter[]{new InputFilter.LengthFilter(501)});
        share = button("允许电脑读取本条线索", this::expose);
        button("停止并清空", this::clear);
        status = label("", 16);
        privacy = label("", 14);
        button("在手机预览电脑稿件", () -> {
            if (ready()) startActivity(new Intent(this, DraftActivity.class));
        });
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
            counts = SharedCounts.parse(text);
            if (counts != null) {
                showMode();
                status.setText("请先核对编号和计数。分享文本无法证明平台账号身份。");
                return;
            }
            String single = text.trim();
            if (single.length() <= 400 && ARTICLE.matcher(single).matches()) {
                article = single;
                showMode();
                status.setText("请核对网址，确认内容公开后再允许电脑读取。");
                return;
            }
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

    private void showMode() {
        boolean linking = article != null;
        heading.setText(linking ? "公开文章 · 核对网址" : "小红书 · 公开评论");
        help.setText(linking ? article : "请核对收件账号和笔记编号。没有评论编号时只登记人工线索。不要填写密码、验证码、私信或分享口令。");
        int visibility = linking || counts != null ? View.GONE : View.VISIBLE;
        account.setVisibility(visibility);
        post.setVisibility(visibility);
        comment.setVisibility(visibility);
        compare.setVisibility(checking ? View.GONE : visibility);
        sent.setVisibility(checking ? View.VISIBLE : View.GONE);
        share.setText(linking ? "允许电脑核对公开文章" : "允许电脑读取本条线索");
        privacy.setText(linking
            ? "已获调试授权的电脑可以在 90 秒内读取站点及网址摘要、路径类型和本次编号。不会打开链接或读取正文。"
            : "仅在当前页面开放 90 秒。获调试授权的电脑可读取这三个编号。回到后台会停止共享，应用不会上传或回复。");
        if (counts != null) {
            heading.setText("小红书 · 分享作品计数");
            help.setText(counts.preview());
            share.setText("允许电脑核对作品计数");
            privacy.setText("仅在前台开放 90 秒。已获调试授权的电脑可读取编号、计数、时间和本次事件编号。不会打开链接或传输分享原文。");
        } else if (checking) {
            heading.setText("核对已发回复");
            help.setText("仅填写已发出的公开文字，勿填私信、密码或验证码。电脑只接收编号和本次文字摘要，确认后只读核对网页。");
            share.setText("允许电脑核对回复摘要");
            privacy.setText("回复文字不写入存储。请使用可信输入法。共享时请保持前台，90 秒后清空。");
        }
    }

    private static String digest(String value) {
        try {
            byte[] raw = MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8));
            StringBuilder text = new StringBuilder();
            for (byte part : raw) text.append(String.format(Locale.ROOT, "%02x", part & 255));
            return text.toString();
        } catch (NoSuchAlgorithmException missing) {
            throw new IllegalStateException(missing);
        }
    }

    private void expose() {
        if (!ready() || record != null) return;
        if (counts != null) {
            display(counts.encode(UUID.randomUUID().toString()));
            return;
        }
        if (article != null) {
            Matcher match = ARTICLE.matcher(article);
            if (!match.matches()) return;
            String route = match.group(2);
            String protocol = LEGACY.matcher(route).matches() ? (route.contains("/") ? "a2" : "a1") : "a3";
            display(String.join(".", protocol, UUID.randomUUID().toString(),
                digest(match.group(1)), route, digest(article)));
            return;
        }
        String owner = account.getText().toString().trim();
        String note = post.getText().toString().trim();
        String reply = comment.getText().toString().trim();
        if (!owner.matches("[A-Za-z0-9_-]{1,80}") || !note.matches("[A-Za-z0-9_-]{1,80}") ||
            !reply.matches("[A-Za-z0-9_-]{0,80}")) {
            status.setText("请只填写编号，限 80 个英文字母、数字、下划线或短横线。");
            return;
        }
        String event = UUID.randomUUID().toString();
        if (checking) {
            String words = Normalizer.normalize(sent.getText().toString().trim(), Normalizer.Form.NFC);
            if (reply.isEmpty() || words.isEmpty() || words.length() > 500 || sent.length() > 500 ||
                    words.matches("(?s).*[\\x00-\\x09\\x0b-\\x1f\\x7f\\u202a-\\u202e\\u2066-\\u2069].*")) {
                status.setText("请填写原评论编号及 1 至 500 字的公开回复，去除特殊控制字符。");
                return;
            }
            String proof = digest(digest(event) + "\n" + words);
            sent.setText("");
            display(String.join(".", "v2", event, owner, note, reply, proof));
            return;
        }
        display(String.join(".", "v1", event, owner, note, reply));
    }

    private void display(String value) {
        record = value;
        deadline = SystemClock.elapsedRealtime() + 90000;
        editable(false);
        status.setText(checking ? "正在展示摘要。请在电脑「连接手机」中读取线索，并确认只读核对。" :
                "正在展示本条线索，请到电脑的「连接手机」中接收。");
        status.postDelayed(expire, 90000);
    }

    private void editable(boolean enabled) {
        account.setEnabled(enabled);
        post.setEnabled(enabled);
        comment.setEnabled(enabled);
        sent.setEnabled(enabled);
        compare.setEnabled(enabled);
        share.setEnabled(enabled);
    }

    private final Runnable expire = this::clear;

    private void clear() {
        status.removeCallbacks(expire);
        record = null;
        article = null;
        counts = null;
        checking = false;
        sent.setText("");
        showMode();
        editable(true);
        account.setText("");
        post.setText("");
        comment.setText("");
        status.setText("未共享");
    }

    String snapshot(String route) {
        if (!ready() || record == null || SystemClock.elapsedRealtime() >= deadline) return "closed";
        if (counts != null) return route.equals("metrics") ? counts.snapshot(record) : "closed";
        return route.equals(article == null ? "current" : "article") ? record : "closed";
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
        if (!focused && (record != null || checking)) clear();
    }
}
