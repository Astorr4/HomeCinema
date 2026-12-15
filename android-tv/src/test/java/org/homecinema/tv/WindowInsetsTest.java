package org.homecinema.tv;

import static org.junit.Assert.assertEquals;

import android.app.Activity;
import android.graphics.Insets;
import android.view.WindowInsets;
import android.widget.FrameLayout;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;

import org.homecinema.ui.HomeCinemaUi;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public final class WindowInsetsTest {
    @Test
    public void catalogueUsesSafeAreaAndKeyboardWithoutAddingInsetsTwice() {
        Activity activity = Robolectric.buildActivity(Activity.class).setup().get();
        FrameLayout root = new FrameLayout(activity);
        activity.setContentView(root);
        HomeCinemaUi.fitWindow(activity, root, true);

        WindowInsets keyboard = new WindowInsets.Builder()
                .setInsets(WindowInsets.Type.statusBars(), Insets.of(0, 28, 0, 0))
                .setInsets(WindowInsets.Type.displayCutout(), Insets.of(8, 35, 10, 0))
                .setInsets(WindowInsets.Type.navigationBars(), Insets.of(0, 0, 0, 24))
                .setInsets(WindowInsets.Type.ime(), Insets.of(0, 0, 0, 210))
                .setVisible(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout()
                        | WindowInsets.Type.ime(), true)
                .build();
        root.dispatchApplyWindowInsets(keyboard);
        root.dispatchApplyWindowInsets(keyboard);
        assertEquals(8, root.getPaddingLeft());
        assertEquals(35, root.getPaddingTop());
        assertEquals(10, root.getPaddingRight());
        assertEquals(210, root.getPaddingBottom());

        root.dispatchApplyWindowInsets(new WindowInsets.Builder(keyboard)
                .setVisible(WindowInsets.Type.ime(), false).build());
        assertEquals(24, root.getPaddingBottom());
    }
}
