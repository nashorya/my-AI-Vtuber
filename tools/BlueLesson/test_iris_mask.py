"""Run BLUE_TEST_GL=1 python -m unittest test_iris_mask on a compatibility display."""

import os
import unittest

import numpy as np

from blue_mesh import IrisMask


@unittest.skipUnless(os.environ.get("BLUE_TEST_GL") == "1", "needs a GL display")
class TestIrisMask(unittest.TestCase):
    def test_coverage_tint_clipping_and_reuse(self):
        import pygame as pg
        from OpenGL import GL as g

        pg.display.init()
        self.addCleanup(pg.display.quit)
        pg.display.set_mode((128, 128), pg.OPENGL | pg.DOUBLEBUF)
        g.glViewport(0, 0, 128, 128)
        g.glEnable(g.GL_BLEND)
        g.glBlendFunc(g.GL_SRC_ALPHA, g.GL_ONE_MINUS_SRC_ALPHA)
        g.glEnable(g.GL_TEXTURE_2D)
        g.glEnableClientState(g.GL_VERTEX_ARRAY)
        g.glEnableClientState(g.GL_TEXTURE_COORD_ARRAY)

        # Four bands of known mask coverage. The red channel of the mask
        # texture must never tint the iris, only alpha should reach it.
        textures = g.glGenTextures(2)
        for texture, pixels in zip(textures, (
            [(255, 0, 0, a) for a in (0, 64, 128, 255)],
            [(255, 255, 255, 255)],
        )):
            g.glBindTexture(g.GL_TEXTURE_2D, texture)
            g.glTexImage2D(g.GL_TEXTURE_2D, 0, g.GL_RGBA8, len(pixels), 1, 0,
                           g.GL_RGBA, g.GL_UNSIGNED_BYTE, np.array(pixels, np.uint8))
            for mode in (g.GL_TEXTURE_MIN_FILTER, g.GL_TEXTURE_MAG_FILTER):
                g.glTexParameteri(g.GL_TEXTURE_2D, mode, g.GL_NEAREST)

        uv = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], np.float32)
        iris = uv * 2 - 1
        mask = IrisMask(g)
        for offset in (-0.25, 0.25):
            white = iris * 0.5
            white[:, 0] += offset

            def emit(i):
                g.glBindTexture(g.GL_TEXTURE_2D, textures[i])
                g.glVertexPointer(2, g.GL_FLOAT, 0, (white, iris)[i])
                g.glTexCoordPointer(2, g.GL_FLOAT, 0, uv)
                g.glDrawArrays(g.GL_QUADS, 0, 4)

            g.glClearColor(0, 0, 0, 0)
            g.glClear(g.GL_COLOR_BUFFER_BIT)
            g.glColor4f(0.5, 1, 1, 1)
            mask.draw(g, emit, 0, 1, white, iris)
            raw = g.glReadPixels(0, 64, 128, 1, g.GL_RGB, g.GL_UNSIGNED_BYTE)
            row = np.frombuffer(raw, np.uint8).reshape(128, 3)
            mid = int(64 + 64 * offset)
            samples = row[mid + np.array([-40, -24, -8, 8, 24, 40])]
            alpha = np.array([0, 0, 64, 128, 255, 0])
            expected = alpha[:, None] * [0.5, 1, 1]
            np.testing.assert_allclose(samples, expected, atol=2)
            self.assertEqual(g.glGetIntegerv(g.GL_DRAW_FRAMEBUFFER_BINDING), 0)
            self.assertEqual(g.glGetIntegerv(g.GL_ACTIVE_TEXTURE), g.GL_TEXTURE0)
            self.assertEqual(g.glGetIntegerv(g.GL_CLIENT_ACTIVE_TEXTURE), g.GL_TEXTURE0)
            self.assertEqual(g.glGetError(), g.GL_NO_ERROR)
