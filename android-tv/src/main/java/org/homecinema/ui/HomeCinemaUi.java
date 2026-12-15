package org.homecinema.ui;

import android.app.Activity;
import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.os.Build;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

public final class HomeCinemaUi {
    public static final int BACKGROUND = 0xff1d1f20;
    public static final int TEXT = 0xfff4f4f5;
    public static final int MUTED = 0xffbec4cb;
    public static final int ACCENT = 0xffdce7ff;
    public static final int DANGER = 0xffffb9ad;
    private static final int PANEL = 0xff2b2e31;
    private static final int PRIMARY_TEXT = 0xff192236;
    private static final int[] FOCUSED = { android.R.attr.state_focused };
    private static final int[] PRESSED = { android.R.attr.state_pressed };

    public enum Action { PRIMARY, SECONDARY, DESTRUCTIVE }

    private HomeCinemaUi() {}

    public static int dp(Context context, int value) {
        return Math.round(context.getResources().getDisplayMetrics().density * value);
    }

    public static void fitWindow(Activity activity, View root, boolean includeKeyboard) {
        if (Build.VERSION.SDK_INT < 30) return;
        activity.getWindow().setDecorFitsSystemWindows(false);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            int types = WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout();
            if (includeKeyboard && insets.isVisible(WindowInsets.Type.ime())) {
                types |= WindowInsets.Type.ime();
            }
            Insets safe = insets.getInsets(types);
            view.setPadding(safe.left, safe.top, safe.right, safe.bottom);
            return WindowInsets.CONSUMED;
        });
        root.requestApplyInsets();
    }

    public static TextView text(Context context, String value, int size, int color, boolean bold) {
        TextView view = new TextView(context);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        if (bold) view.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        return view;
    }

    public static Button button(Context context, String label, Action style) {
        Button button = new Button(context);
        button.setText(label);
        button.setAllCaps(false);
        button.setTextSize(15);
        button.setMinHeight(dp(context, 48));
        button.setPadding(dp(context, 16), dp(context, 10), dp(context, 16), dp(context, 10));
        int color = style == Action.PRIMARY ? ACCENT : style == Action.DESTRUCTIVE ? 0xff423033 : PANEL;
        int textColor = style == Action.PRIMARY ? PRIMARY_TEXT : style == Action.DESTRUCTIVE ? DANGER : TEXT;
        StateListDrawable backgrounds = new StateListDrawable();
        backgrounds.addState(PRESSED, rounded(context, 0xffb7c8f0, false));
        backgrounds.addState(FOCUSED, rounded(context, TEXT, true));
        backgrounds.addState(new int[0], rounded(context, color, false));
        button.setBackground(backgrounds);
        button.setTextColor(new ColorStateList(new int[][] { PRESSED, FOCUSED, new int[0] },
                new int[] { PRIMARY_TEXT, PRIMARY_TEXT, textColor }));
        return button;
    }

    public static LinearLayout column(Context context) {
        LinearLayout layout = new LinearLayout(context);
        layout.setOrientation(LinearLayout.VERTICAL);
        return layout;
    }

    public static LinearLayout panel(Context context) {
        LinearLayout layout = column(context);
        layout.setBackground(rounded(context, PANEL, false));
        int pad = dp(context, 18);
        layout.setPadding(pad, pad, pad, pad);
        return layout;
    }

    public static void row(LinearLayout parent, View child, int top) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.topMargin = dp(parent.getContext(), top);
        parent.addView(child, params);
    }

    public static ScrollView page(Context context, LinearLayout content, boolean centerVertically) {
        ScrollView scroll = new ScrollView(context);
        scroll.setFillViewport(true);
        FrameLayout surface = new FrameLayout(context) {
            @Override protected void onMeasure(int widthSpec, int heightSpec) {
                int safeWidth = MeasureSpec.getSize(widthSpec) - getPaddingLeft() - getPaddingRight();
                content.getLayoutParams().width = Math.min(dp(context, 580), Math.max(0, safeWidth));
                super.onMeasure(widthSpec, heightSpec);
            }
        };
        int outer = dp(context, 20);
        surface.setPadding(outer, outer, outer, outer);
        int gravity = Gravity.CENTER_HORIZONTAL | (centerVertically ? Gravity.CENTER_VERTICAL : Gravity.TOP);
        surface.addView(content, new FrameLayout.LayoutParams(-1, -2, gravity));
        scroll.setBackgroundColor(BACKGROUND);
        scroll.addView(surface, new ScrollView.LayoutParams(-1, -2));
        return scroll;
    }

    private static GradientDrawable rounded(Context context, int color, boolean focused) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(color);
        shape.setCornerRadius(dp(context, 12));
        if (focused) shape.setStroke(dp(context, 3), 0xff8aaadb);
        return shape;
    }
}
