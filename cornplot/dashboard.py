import pickle, csv
from math import log2, floor
from typing import Any
from pathlib import Path

from PyQt6.QtCore import QPointF, QLineF, QRectF, pyqtSlot as Slot, Qt, QMutexLocker, QMutex, pyqtSignal as Signal
from PyQt6.QtWidgets import QMessageBox, QWidget
from PyQt6.QtGui import QPainter, QPen, QColor, QFont, QFontMetrics, QPolygonF, QLinearGradient
from numpy import sort as np_sort

from .axles import Axles
from .auxiliary_line import AuxiliaryLine
from .utils import *
from .color_generator import ColorGenerator
from .colors import *
from .plot import Plot
from .value_rectangle import ValueRectangle
from .cornplot_window import CornplotWindow
from .point import Point
from .array_utils import *


VALUE_FONT = QFont("Consolas, Courier New", 10)
VALUE_FONT.setBold(True)


mutex = QMutex()


class Dashboard(Axles):
    dark_signal = Signal(bool)
    __MAX_POINTS = 5000

    def __init__(self, widget: QWidget, x: int, y: int, w: int, h: int, full_version=True) -> None:
        super().__init__(widget, x, y, w, h)

        self.__plots: list[Plot] = list()

        self.__color_generator = ColorGenerator()
        self.__window: CornplotWindow | None = None

        self._pointsToSelect = 0
        self._selectingPointGraph = -1
        self.__selected_point = SelectedPoint(0, 0, -1)

        self.__msgBox: QMessageBox | None = None

        self.__points: dict[str, Point] = dict()
        self.__auxiliary_lines: list[AuxiliaryLine] = list()
        self.__draw_aux_lines = True
        self.__full_version = full_version

    def hideEvent(self, a0):
        if self.__window and self.__window.isVisible():
            self.__window.close()

    def __get_checkbox_x(self) -> int:
        chb_x = self._MIN_X
        for plt in self.__plots:
            chb_x += plt.get_checkbox_width()
        return chb_x
    
    def add_plots_from_file(self, file_name: str, plot_labels=None):
        if len(file_name) <= 0:
            return
        
        if file_name.lower().endswith(".cplt"):
            self.import_from_cplt_file(file_name)
        elif file_name.lower().endswith(".csv"):
            try:
                with open(file_name, "r", newline='') as f:
                    reader = csv.reader(f)
                    x_arr = array("d")
                    y_arrays = list()
                    for i, row in enumerate(reader):
                        if i == 0:
                            for j in range(len(row) - 1):
                                y_arrays.append(array("d"))
                        try:
                            values = list(map(float, row))     
                        except:
                            continue
                        x_arr.append(values[0])
                        for j in range(len(values) - 1):
                            y_arrays[j].append(values[j + 1])
            except FileNotFoundError:
                return
            
            for i, y_arr in enumerate(y_arrays):
                label = Path(file_name).stem + f" - {i + 1}" if plot_labels is None or i >= len(plot_labels) else plot_labels[i]
                self.add_plot(x_arr, y_arr, name=label)
        else:
            raise TypeError("Неподдерживаемый формат файла!")

    def add_plot(self, x_arr, y_arr=None, name='', linewidth=2.0, linestyle='solid',
                 color=None, accurate=False, initial_ts=0) -> str | None:
        """Добавить статичный график"""

        if not hasattr(x_arr, "__iter__"):
            return None
        if y_arr is None:
            y_arr = x_arr
            x_arr = list(range(len(y_arr)))
        elif not hasattr(y_arr, "__iter__"):
            return None
        if len(x_arr) != len(y_arr) or len(x_arr) < 2:
            return None

        # все значения графика в одной точке
        if max(x_arr) - min(x_arr) == 0 and max(y_arr) - min(y_arr) == 0:
            return None
        
        self.set_initial_timestamp(initial_ts)

        x_tmp = array("d", x_arr)
        y_tmp = array("d", y_arr)
        if len(name) == 0:
            name = f"График {len(self.__plots) + 1}"
        self.__plots.append(Plot(self, x_tmp, y_tmp, self.__get_pen(color, linewidth, linestyle), 
                                 name=name, accurate=accurate, hist=False, checkbox_x=self.__get_checkbox_x()))
        self.__plots[-1].redraw_signal.connect(self.__process_checkbox_press)
        self.__plots[-1].set_dark(self.dark)

        max_x = self.__plots[-1].max(0)
        min_x = self.__plots[-1].min(0)
        if min_x < self._x_axle.min or len(self.__plots) == 1:
            if self._x_axle.logarithmic:
                if min_x > 0:
                    self._x_axle.min = min_x
                else:
                    self._x_axle.min = 0.01
            else:
                self._x_axle.min = min_x
        self._set_x_start(self._x_axle.min)

        if max_x >= self._x_axle.max or len(self.__plots) == 1:
            self._x_axle.max = max_x
        self._set_x_stop(self._x_axle.max)

        self._calculate_y_parameters()
        self._recalculate_window_coords()
        self._update_step_y()
        self._update_step_x()
        self._update_x_borders(self._x_axle.min, self._x_axle.max)

        if self.__window:
            self.__window.update_plot_info(self.__plots)

        self.update()
        return name
    
    def fill_between(self, x, y1, y2, name='', opacity=128, color=None):
        if not hasattr(x, "__iter__") or not hasattr(y1, "__iter__") or not hasattr(y2, "__iter__"):
            return None
        
        x_tmp = array("d", x)
        y1_tmp = array("d", y1)
        y2_tmp = array("d", y2)
        if len(name) == 0:
            plt_name = f"График {len(self.__plots) + 1}"
        else:
            plt_name = name

        pen = self.__get_pen(color, 2, "solid", opacity)

        self.__plots.append(Plot(self, x_tmp, y1_tmp, pen, name=plt_name, checkbox_x=self.__get_checkbox_x()))
        self.__plots[-1].redraw_signal.connect(self.__process_checkbox_press)
        self.__plots[-1].set_dark(self.dark)

        if len(name) == 0:
            plt_name = f"График {len(self.__plots) + 1}"
        else:
            plt_name = name + '_'
        self.__plots.append(Plot(self, x_tmp, y2_tmp, pen, name=plt_name, checkbox_x=None))
        self.__plots[-1].redraw_signal.connect(self.__process_checkbox_press)
        self.__plots[-1].set_dark(self.dark)

        self.__plots[-1].set_filling_with(len(self.__plots) - 2)
        self.__plots[-2].set_filling_with(len(self.__plots) - 1)

        max_x = self.__plots[-1].max(0)
        min_x = self.__plots[-1].min(0)
        if min_x < self._x_axle.min or len(self.__plots) == 2:
            if self._x_axle.logarithmic:
                if min_x > 0:
                    self._x_axle.min = min_x
                else:
                    self._x_axle.min = 0.01
            else:
                self._x_axle.min = min_x
        self._set_x_start(self._x_axle.min)

        if max_x >= self._x_axle.max or len(self.__plots) == 2:
            self._x_axle.max = max_x
        self._set_x_stop(self._x_axle.max)

        self._calculate_y_parameters()
        self._recalculate_window_coords()
        self._update_step_y()
        self._update_step_x()
        self._update_x_borders(self._x_axle.min, self._x_axle.max)
    
    def update_plot(self, name: str, x_arr, y_arr=None, rescale_y=False):
        if not hasattr(x_arr, "__iter__"):
            return False
        if y_arr is None:
            y_arr = x_arr
            x_arr = list(range(len(y_arr)))
        elif not hasattr(y_arr, "__iter__"):
            return False
        
        for plt in self.__plots:
            if plt.name == name:
                x_tmp = array("d", x_arr)
                y_tmp = array("d", y_arr)
                plt.update_x_array(x_tmp)
                plt.update_y_array(y_tmp)

                max_x = plt.max(0)
                min_x = plt.min(0)
                if min_x < self._x_axle.min or len(self.__plots) == 1:
                    if self._x_axle.logarithmic:
                        if min_x > 0:
                            self._x_axle.min = min_x
                        else:
                            self._x_axle.min = 0.01
                    else:
                        self._x_axle.min = min_x

                if max_x >= self._x_axle.max or len(self.__plots) == 1:
                    self._x_axle.max = max_x

                if len(self.__plots) == 1:
                    self._set_x_start(self._x_axle.min)
                    self._set_x_stop(self._x_axle.max)
                    self._update_x_borders(self._x_axle.min, self._x_axle.max)
                if rescale_y:
                    self._calculate_y_parameters()
                self._recalculate_window_coords()
                self._update_step_y()
                self._update_step_x()
                self._force_redraw()
                break
    
    def add_animated_plot(self, name: str, color=None, x_size=30, linewidth=2, linestyle='solid', 
                          limit_data=True, save_data=False, real_time=False) -> bool:
        if len(name) == 0:
            return False
        
        if real_time:
            self.enable_human_time_display()

        if len(self.__plots) == 0 or self._x_axle.real_size < x_size:
            self._x_axle.stop = x_size
            self._x_axle.max = x_size
            self._x_axle.real_size = x_size
            self._x_axle.start = 0
            self._x_axle.min = 0
            self._update_step_x()
            self._update_x_borders(self._x_axle.min, self._x_axle.max)
        self.__plots.append(Plot(self, array("d"), array("d"), self.__get_pen(color, linewidth, linestyle), name=name, checkbox_x=self.__get_checkbox_x(), 
                                 animated=True, x_size=x_size, limited=limit_data, save_data=save_data, real_time=real_time))
        self.__plots[-1].redraw_signal.connect(self.__process_checkbox_press)
        self.__plots[-1].set_dark(self.dark)
        self._set_animated(True)
        return True
    
    def add_histogram(self, data, interval_count=0, name="", color=None, probabilities=False):
        """Добавить гистограмму. Если аргумент probabilities равен True, по оси Y откладываются относительные частоты появления
        экземпляров данных, иначе - количество появлений."""
        if interval_count <= 0:
            interval_count = 1 + floor(log2(len(data)))

        x0 = min(data)
        xk = max(data)

        y = [0] * interval_count
        n_bin = 0
        intervals = [x0 + (xk - x0) / interval_count * i for i in range(interval_count + 1)]
        x = [(intervals[i + 1] + intervals[i]) / 2 for i in range(interval_count)]

        for val in np_sort(data):
            while val > intervals[n_bin + 1] and n_bin < interval_count - 1:
                n_bin += 1
            try:
                y[n_bin] += 1
            except IndexError:
                y[n_bin - 1] += 1
        summa = sum(y)
        if probabilities:
            y = [yi / summa for yi in y]

        if color is None:
            color = self.__color_generator.get_color()
            heatmap = False
        elif color == 'heatmap':
            heatmap = True
            color = self.__color_generator.get_color()
        else:
            color = QColor(color)
            heatmap = False

        pen = QPen(QColor(color), 2)
        pen.setStyle(Qt.PenStyle.SolidLine)
        if len(name) == 0:
            name = f"Гистограмма {len(self.__plots) + 1}"

        x = array("d", x)
        y = array("d", y)
        self.__plots.append(Plot(self, x, y, pen, name=name, accurate=True, hist=True, heatmap=heatmap, checkbox_x=self.__get_checkbox_x(),
                                 hist_data=data))
        self.__plots[-1].redraw_signal.connect(self.__process_checkbox_press)
        self.__plots[-1].set_dark(self.dark)

        if x0 < self._x_axle.min or len(self.__plots) == 1:
            self._x_axle.min = x0
        if xk >= self._x_axle.max or len(self.__plots) == 1:
            self._x_axle.max = xk

        if self._x_axle.min < self._x_axle.start:
            self._x_axle.start = self._x_axle.min
        if self._x_axle.max > self._x_axle.stop:
            self._x_axle.stop = self._x_axle.max
        self._x_axle.real_size = self._x_axle.stop - self._x_axle.start

        self._calculate_y_parameters()
        self._recalculate_window_coords()
        self._update_step_y()
        self._update_step_x()
        self._update_x_borders(self._x_axle.min, self._x_axle.max)

        if self.__window:
            self.__window.update_plot_info(self.__plots)
        self._force_redraw()

        return True
    
    def add_density_histogram(self, data, interval_count=0, name="", color=None):
        """Аналогично гистограмме, но в этом случае строится гистограмма плотности вероятности."""
        if interval_count <= 0:
            interval_count = 1 + floor(log2(len(data)))

        x0 = min(data)
        xk = max(data)

        y = [0] * interval_count
        n_bin = 0
        intervals = [x0 + (xk - x0) / interval_count * i for i in range(interval_count + 1)]
        x = [(intervals[i + 1] + intervals[i]) / 2 for i in range(interval_count)]
        dx = x[1] - x[0]

        for val in np_sort(data):
            while val > intervals[n_bin + 1] and n_bin < interval_count - 1:
                n_bin += 1
            try:
                y[n_bin] += 1
            except IndexError:
                y[n_bin - 1] += 1
        summa = sum(y)
        y = [yi / (summa * dx) for yi in y]

        if color is None:
            color = self.__color_generator.get_color()
            heatmap = False
        elif color == 'heatmap':
            heatmap = True
            color = self.__color_generator.get_color()
        else:
            color = color
            heatmap = False

        pen = QPen(QColor(color), 2)
        pen.setStyle(Qt.PenStyle.SolidLine)
        if len(name) == 0:
            name = f"Гистограмма {len(self.__plots) + 1}"

        x = array("d", x)
        y = array("d", y)
        self.__plots.append(Plot(self, x, y, pen, name=name, accurate=True, hist=True, heatmap=heatmap, checkbox_x=self.__get_checkbox_x(),
                                 hist_data=data))
        self.__plots[-1].redraw_signal.connect(self.__process_checkbox_press)
        self.__plots[-1].set_dark(self.dark)

        if x0 < self._x_axle.min or len(self.__plots) == 1:
            self._x_axle.min = x0
        if xk >= self._x_axle.max or len(self.__plots) == 1:
            self._x_axle.max = xk

        if self._x_axle.min < self._x_axle.start:
            self._x_axle.start = self._x_axle.min
        if self._x_axle.max > self._x_axle.stop:
            self._x_axle.stop = self._x_axle.max
        self._x_axle.real_size = self._x_axle.stop - self._x_axle.start

        self._calculate_y_parameters()
        self._recalculate_window_coords()
        self._update_step_y()
        self._update_step_x()
        self._update_x_borders(self._x_axle.min, self._x_axle.max)

        if self.__window:
            self.__window.update_plot_info(self.__plots)
        self._force_redraw()

        return True

    def add_point_to_animated_plot(self, name, x: float, y: float) -> bool:
        if self.is_paused():
            return False
        for plt in self.__plots:
            if plt.name == name:
                if not plt.animated:
                    break

                x, y, first_point = plt.add_element(x, y)

                if first_point:
                    if x > self._x_axle.start:
                        self._x_axle.start = x
                        self._x_axle.stop = x + self._x_axle.real_size
                        self._x_axle.min = x
                        self._x_axle.max = self._x_axle.stop
                        self._update_x_borders(self._x_axle.start, self._x_axle.stop)
                else:
                    if x > self._x_axle.stop:
                        self._x_axle.stop = x
                        self._x_axle.max = x
                        if plt.limited:
                            self._x_axle.start = self._x_axle.stop - self._x_axle.real_size
                            if not plt.save_data:
                                self._x_axle.min = self._x_axle.start
                        else:
                            self._x_axle.real_size = self._x_axle.stop - self._x_axle.start
                            self._update_step_x()
                    self._update_x_borders(self._x_axle.start, self._x_axle.stop)

                self._calculate_y_parameters()
                self._update_step_y()

                self._recalculate_window_coords()

                if plt.limited and len(plt.X) > 2 and plt.X[-1] - plt.X[-2] > plt.x_size:
                    self.restart_animation()
                return True
        return False
    
    def add_auxiliary_line(self, equation: str) -> bool:
        line = AuxiliaryLine()
        if not line.set_equation(equation):
            return False
        line.set_x_limits(self._x_axle.min, self._x_axle.max)
        line.recalculate()
        self.__auxiliary_lines.append(line)
        return True
    
    @Slot()
    def __process_checkbox_press(self):
        self._calculate_y_parameters()
        self._update_step_y()
        self._recalculate_window_coords()
        self.update()

    def __get_pen(self, color, linewidth: float, linestyle: str, opacity=255) -> QPen:
        if color is None:
            color = self.__color_generator.get_color()
        else:
            color = color
        color = QColor(color)
        color.setAlpha(opacity)
        pen = QPen(color, linewidth)
        if linestyle == 'dash':
            pen.setStyle(Qt.PenStyle.DashLine)
        elif linestyle == 'dot':
            pen.setStyle(Qt.PenStyle.DotLine)
        elif linestyle == 'dash-dot':
            pen.setStyle(Qt.PenStyle.DashDotLine)
        elif linestyle == 'dash-dot-dot':
            pen.setStyle(Qt.PenStyle.DashDotDotLine)
        else:
            pen.setStyle(Qt.PenStyle.SolidLine)
        pen.setCapStyle(Qt.PenCapStyle.SquareCap)
        pen.setWidthF(linewidth)
        return pen

    def delete_all_plots(self) -> None:
        """Удалить все графики"""
        self._x_axle.start = 0
        self._x_axle.stop = 10
        self._y_axle.start = 0
        self._y_axle.stop = 1

        self._x_axle.min = 0
        self._x_axle.max = 10
        self._y_axle.min = 0
        self._y_axle.max = 1
        self._x_axle.real_size = self._x_axle.stop - self._x_axle.start
        self._y_axle.real_size = self._y_axle.stop - self._y_axle.start
        self.__plots.clear()
        self._force_redraw()
        self._update_step_x()
        self._update_step_y()
        self.__color_generator.reset()
    
    def delete_plot(self, name):
        index = -1
        for i, plt in enumerate(self.__plots):
            if plt.name == name:
                index = i
                break
        if index == -1:
            return

        self.__plots.pop(index)

        self._calculate_x_parameters()
        self._calculate_y_parameters()
        self._update_step_y()
        self._recalculate_window_coords()
        self.__color_generator.one_color_back()

        if self.__window:
            self.__window.update_plot_info(self.__plots)

        w = self._MIN_X
        for plt in self.__plots:
            plt.set_checkbox_x(w)
            w += plt.get_checkbox_width()

        self.update()

    @Slot(int, int)
    def __begin_point_selection(self, plt_num, n_points=1):
        if plt_num >= len(self.__plots) or self.is_animated() and not self.is_paused():
            return
        self.__plots[plt_num].selectedPoints.clear()
        self._selectingPointGraph = plt_num
        self._pointsToSelect = n_points
    
    def _redraw(self) -> None:
        if not self.visible:
            return
        super()._redraw()

        scanner_coords = self._scanner_coords()
        n_scanners = self._scanner_count()
        value_rects: list[list[ValueRectangle]] = [list() for _ in range(n_scanners)]
        
        self._qp.setClipRect(QRectF(self._MIN_X, self._MIN_Y - 1, self.width(), self.height() - self._OFFSET_Y_UP - self._OFFSET_Y_DOWN + 1))
        self.__draw_auxiliary_lines()

        fill_between_plots: list[tuple[Plot, Plot]] = list()
        added_indexes = set()
        for i, plt in enumerate(self.__plots):
            if plt.visible:
                if plt.is_filling_between():
                    if i not in added_indexes:
                        fill_between_plots.append((plt, self.__plots[plt.filling_between_with()]))
                        added_indexes.add(i)
                        added_indexes.add(plt.filling_between_with())

        for plt1, plt2 in fill_between_plots:
            if plt1.visible and plt2.visible:
                self._qp.setPen(QColor(0, 0, 0, 0))
                self._qp.setBrush(plt1.pen.color())
                self._qp.drawPolygon(QPolygonF(plt1.points + list(reversed(plt2.points))))
        
        for plt in self.__plots:
            if plt.visible:
                with QMutexLocker(mutex):
                    self.__redraw_plot(plt)
                for i in range(n_scanners):
                    rects = self.__create_value_pointer(scanner_coords[i], plt)
                    if rects:
                        for rect in rects:
                            value_rects[i].append(rect)

        self.__draw_points()
        
        for rects in value_rects:
            for i_fixed in range(len(rects)):
                for i_mobile in range(i_fixed + 1, len(rects)):
                    if not rects[i_mobile].intersects(rects[i_fixed]):
                        continue
                    if rects[i_mobile].move_left:
                        rects[i_mobile].moveLeft(rects[i_fixed].x() - rects[i_mobile].width() - 5)
                    else:
                        rects[i_mobile].moveLeft(rects[i_mobile].x() + rects[i_fixed].width() + 5)
        
        self._draw_scale_lines()
        self._draw_scaling_rect()
        self._draw_scanner_lines(value_rects)
        self.__draw_point_on_graph()
        self._draw_x_slider()
        self._qp.setClipRect(QRectF(0, 0, self.width(), self.height()))
        if not self.is_animated() or self.is_paused():
            self._redraw_required = False

    def __create_value_pointer(self, xwin, plt: Plot):
        if len(plt.Y) <= 1:
            return None
        x_real = self._window_to_real_x(xwin - self._MIN_X)
        nearest = plt.get_nearest(x_real)

        res: tuple[ValueRectangle, ...] = tuple()
        for _, i in nearest:
            y = plt.Y[i]
            ywin = max(self._real_to_window_y(y), self._MIN_Y)
            ywin = min(ywin, self._MAX_Y)

            if len(nearest) > 1 and (y > self._y_axle.stop or y < self._y_axle.start):
                continue

            digits_count = get_digit_count_after_dot(self._y_axle.grid_step) + 1
            if self._y_axle.grid_step <= 1.0:
                digits_count = max(3, digits_count)
            y /= self._y_axle.divisor
            tmp_str = round_value(y, digits_count)

            text_width = QFontMetrics(VALUE_FONT).horizontalAdvance(tmp_str)

            yrect = ywin
            wrect = text_width + 10
            if xwin < self.width() / 2:
                xrect = xwin + 10
            else:
                xrect = xwin - wrect - 10
            hrect = 18

            yrect = min(yrect, self._value_rect_max_y)

            res += ValueRectangle(xrect, yrect, wrect, hrect, tmp_str, plt.pen.color(), QPointF(xwin, ywin), xwin > self.width() / 2),
            if len(res) > 4:
                break
        return res

    def _resize_frame(self):
        super()._resize_frame()
        x = self._MIN_X
        for plt in self.__plots:
            plt.set_checkbox_x(x)
            x += plt.get_checkbox_width()

    def _draw_scanner_lines(self, value_rects: list[list[ValueRectangle]]) -> None:
        super()._draw_scanner_lines(value_rects)
        if len(self.__plots):
            any_hist = any(plt.is_hist for plt in self.__plots)
        else:
            any_hist = False
        for rects in value_rects:
            for rect in rects:
                self._qp.setPen(QColor(255, 255, 255, 127 if any_hist else 0))
                self._qp.setBrush(rect.color)
                self._qp.drawRoundedRect(rect, 5, 5)
                self._qp.setPen(QColor(choose_contrast_color(rect.color)))
                self._qp.setFont(VALUE_FONT)
                self._qp.drawText(rect, Qt.AlignmentFlag.AlignCenter, rect.text)
                
                self._qp.setPen(QPen(rect.color, 10, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap))
                self._qp.drawPoint(rect.point)

    def __redraw_plot(self, plt: Plot) -> None:
        """Перерисовывание одного графика"""
        if len(plt) == 0 or plt.is_filling_between():
            return

        if plt.animated and not self.is_paused():
            Xwin = c_recalculate_window_x(plt.X, self._MIN_X, self._get_width(), self._x_axle.real_size, self._x_axle.start, plt.index0, plt.index1 + 1, 1)
            Ywin = c_recalculate_window_y(plt.Y, self._MIN_Y, self._get_heignt(), self._y_axle.real_size, self._y_axle.stop, plt.index0, plt.index1 + 1, 1)
            if plt.draw_line and plt.pen.style() == Qt.PenStyle.SolidLine and not plt.is_filling_between():
                plt.lines = [QLineF(Xwin[i - 1], Ywin[i - 1], Xwin[i], Ywin[i]) for i in range(1, len(Xwin))]
            if plt.draw_markers or plt.pen.style() != Qt.PenStyle.SolidLine or plt.is_filling_between():
                plt.points = [QPointF(x, y) for x, y in zip(Xwin, Ywin)]

            self.__draw_plot_lines_and_points(plt)
        elif plt.is_hist:
            self.__draw_histogram(plt)
        else:
            self.__draw_plot_lines_and_points(plt)

    def __draw_auxiliary_lines(self):
        if self.__draw_aux_lines:
            self._qp.setPen(QPen(QColor(0xffffff if self.dark else 0), 1.5, Qt.PenStyle.DashLine))
            for line in self.__auxiliary_lines:
                self._qp.drawLine(line.line)

    def paintEvent(self, a0):
        self._qp.begin(self)
        self._qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._redraw()
        self._qp.end()

    def __draw_plot_lines_and_points(self, plt: Plot):
        if plt.draw_line:
            if plt.pen.style() == Qt.PenStyle.SolidLine:
                self._qp.setPen(QPen(plt.pen.color(), plt.pen.widthF()))
                self._qp.drawLines(plt.lines)
            else:
                self._qp.setPen(QPen(plt.pen.color(), plt.pen.widthF(), plt.pen.style()))
                self._qp.drawPolyline(plt.points)
        if plt.draw_markers:
            pen = QPen(plt.pen)
            pen.setWidthF(plt.marker_width)
            self._qp.setPen(pen)
            self._qp.drawPoints(plt.points)

    def __draw_histogram(self, plt: Plot):
        if not plt.x_ascending or len(plt) == 0:
            return

        if not plt.heatmap:
            self._qp.setPen(QColor(0, 0, 0))
            self._qp.setBrush(plt.pen.color())
            self._qp.drawRects(plt.rects)
        else:
            gradient = Gradient(QColor(68, 1, 84), QColor(253, 231, 36))
            gradient.set_color_at(0.5, QColor(33, 141, 140))
            max_h = max(rect.height() for rect in plt.rects)
            min_h = min(rect.height() for rect in plt.rects)
            self._qp.setPen(QColor(0, 0, 0))
            for rect in plt.rects:
                h = rect.height()
                self._qp.setPen(QColor(0xffffff) if self.dark else QColor(0))
                self._qp.setBrush(gradient.get_color((h - min_h) / (max_h - min_h)))
                self._qp.drawRect(rect)

            self._qp.setPen(QColor(0, 0, 0, 0))
            x = self._MIN_X + 5
            y = self._MIN_Y + 5
            w = int(self.width() * 0.2)
            h = 20
            linear_gradient = QLinearGradient(x, y, x + w, y + h)
            linear_gradient.setColorAt(0, QColor(68, 1, 84))
            linear_gradient.setColorAt(0.5, QColor(33, 141, 140))
            linear_gradient.setColorAt(1, QColor(253, 231, 36))

            self._qp.setBrush(linear_gradient)
            self._qp.drawRect(x, y, w, h)

            self._qp.setPen(text_color(self.dark))
            self._qp.setFont(QFont("Consolas, Courier New", 8))
            self._qp.drawText(x, y + h + 10, str(min(plt.Y)))
            self._qp.drawText(x + w - 15, y + h + 10, str(max(plt.Y)))

    def _calculate_x_parameters(self):
        if self.is_animated() and not self.is_paused():
            return
        if len(self.__plots) > 0:
            minimums = [plt.min(0) for plt in self.__plots if plt.visible]
            maximums = [plt.max(0) for plt in self.__plots if plt.visible]
            if len(minimums) > 0:
                min_x = min(minimums)
                max_x = max(maximums)
            else:
                min_x = self._x_axle.start
                max_x = self._x_axle.stop
            if min_x == max_x:
                max_x += 10
        else:
            min_x = 0
            max_x = 10
        if self._x_axle.logarithmic:
            self._x_axle.min = min_x if min_x > 0 else 0.01
        else:
            self._x_axle.min = min_x
        self._x_axle.max = max_x
        if self._x_axle.start < self._x_axle.min:
            self._set_x_start(self._x_axle.min)
        if self._x_axle.stop > self._x_axle.max:
            self._x_axle.start = min_x
            self._set_x_stop(self._x_axle.max)

    def _calculate_y_parameters(self) -> None:
        """Пересчёт параметров оси У. Нужен при вертикальном масштабировании
        или если график оказывается выше текущей верхней границы"""

        super()._calculate_y_parameters()

        all_hist = False
        if len(self.__plots) > 0:
            all_hist = all(plt.is_hist for plt in self.__plots)
            try:
                self._y_axle.max = max(plt.max(1) for plt in self.__plots if plt.visible)
                self._y_axle.min = min(plt.min(1) if not plt.is_hist else 0 for plt in self.__plots if plt.visible)
            except ValueError:
                self._y_axle.max = 1
                self._y_axle.min = 0

            if self._y_axle.logarithmic and self._y_axle.min <= 0:
                self._y_axle.min = 0.01
            if self._y_axle.logarithmic and self._y_axle.max <= self._y_axle.min:
                self._y_axle.max = 0.1
        else:
            self._y_axle.max = 1
            self._y_axle.min = 0 if not self._y_axle.logarithmic else 0.01

        if not self._y_scaled:
            self._set_y_start(0 if not self._y_axle.logarithmic else self._y_axle.min)
            self._set_y_stop(1)
        max_y_list = []
        min_y_list = []
        for plt in self.__plots:
            if not plt.visible or len(plt) == 0:
                continue
            self.__find_indexes(plt)
            max_y_list.append(plt.max(1))
            min_y_list.append(plt.min(1))
        if len(max_y_list) == 0:
            return

        max_y = max(max_y_list)
        min_y = min(min_y_list)
        if max_y == min_y:
            max_y += abs(max_y * 0.1)
            min_y -= abs(min_y * 0.1)

        if self._zero_y_fixed:
            if min_y > 0:
                min_y = 0
            if max_y < 0:
                max_y = 0
        self._Y_STOP_COEFF = (max_y - min_y) / self._Y_STOP_RATIO

        if not self._y_scaled:
            if self._y_axle.logarithmic:
                self._set_y_start(self._y_axle.min)
                self._set_y_stop(self._y_axle.max)
            else:
                ystart = min_y if self._zero_y_fixed and min_y == 0 else min_y - self._Y_STOP_COEFF
                if all_hist:
                    ystart = 0
                ystop = max_y if self._zero_y_fixed and max_y == 0 else max_y + self._Y_STOP_COEFF
                self._set_y_start(ystart)
                self._set_y_stop(ystop)
        
        if self._y_axle.start == self._y_axle.stop:
            self._y_axle.start -=1
            self._y_axle.stop += 1
            self._y_axle.real_size = self._y_axle.stop - self._y_axle.start

    def __draw_point_on_graph(self):
        if self._selectingPointGraph < 0:
            return

        if self.__selected_point.x >= self._MIN_X:
            self._qp.setPen(QColor(210, 210, 210) if self.dark else QColor(0))
            # вертикальная линия у текущей выбираемой точки
            self._qp.drawLine(QLineF(self.__selected_point.x, self._MIN_Y, self.__selected_point.x, self._MAX_Y))

            # сама точка
            self._qp.setPen(QColor(0, 0, 0, 0))
            self._qp.setBrush(QColor(255, 255, 255, alpha=100) if self.dark else QColor(103, 103, 52, alpha=200))
            self._qp.drawEllipse(QPointF(self.__selected_point.x, self.__selected_point.y), 5, 5)

        # возня с прямоугольником со значением
        font = QFont("Consolas, Courier New", 10)
        font.setBold(True)
        self._qp.setFont(font)
        qm = QFontMetrics(font)
        tmp_str = f"{self._window_to_real_x(self.__selected_point.x - self._MIN_X):.2f}; " \
                  f"{self._window_to_real_y(self.__selected_point.y - self._MIN_Y + self._OFFSET_Y_UP):.2f}"  # координаты
        text_width = qm.size(0, tmp_str).width()

        self._qp.setBrush(QColor(0, 162, 232, alpha=255))
        rectX = self.__selected_point.x + 10
        if rectX < self._MIN_X:
            rectX = self.__selected_point.x + 10 + self._MIN_X
        rectW = text_width + 10
        rectH = 17
        rectY = self.__selected_point.y

        tmp_str1 = f"Осталось выбрать: {self._pointsToSelect}"
        text_width1 = qm.size(0, tmp_str1).width()
        rectX1 = rectX - 30 - text_width1
        rectW1 = text_width1 + 10
        rectH1 = 17

        if rectX > self._MAX_X - 200 and rectY >= self._MAX_Y - 60:
            rectY -= 50
        if rectX > self._MAX_X - rectW - 10:
            rectX -= rectW + 20
        rectY1 = rectY - 30
        self._qp.drawRoundedRect(QRectF(rectX, rectY, rectW, rectH), 5, 5)
        self._qp.setPen(QColor(0xFFFFFF))
        self._qp.drawText(QRectF(rectX, rectY, rectW, rectH), Qt.AlignmentFlag.AlignCenter, tmp_str)
        self._qp.setBrush(QColor(29, 69, 154))
        self._qp.setPen(QColor(0, 0, 0, alpha=0))

        if rectX1 <= self._MIN_X:
            rectX1 += rectW1 + 10

        self._qp.drawRoundedRect(QRectF(rectX1, rectY1, rectW1, rectH1), 5, 5)
        self._qp.setPen(QColor(0xFFFFFF))
        self._qp.drawText(QRectF(rectX1, rectY1, rectW1, rectH1), Qt.AlignmentFlag.AlignCenter, tmp_str1)

        points = self.__plots[self._selectingPointGraph].selectedPoints
        graph_x = self.__plots[self._selectingPointGraph].X
        graph_y = self.__plots[self._selectingPointGraph].Y

        # если первая точка уже выбрана, нарисуем линию на её месте
        if len(points) == 1:
            x = self._real_to_window_x(points[0].x)
            self._qp.setPen(QColor(0xB4B4B4) if self.dark else QColor(0))
            self._qp.drawLine(QLineF(x, self._MIN_Y, x, self._MAX_Y))
            self._qp.setPen(QColor(0, 0, 0, 0))
            self._qp.setBrush(QColor(255, 255, 255, 40) if self.dark else QColor(0, 0, 0, 20))

            # нарисуем закрашенную область под графиком
            i0 = min(points[0].i, self.__selected_point.i)
            ik = max(points[0].i, self.__selected_point.i) + 1

            x_p = self._real_to_window_x(graph_x[self.__selected_point.i])
            points_list = [QPointF(max(x, x_p), min(self._real_to_window_y(0), self._MAX_Y + 1)) if i == i0 - 2
                           else QPointF(min(x, x_p), min(self._real_to_window_y(0),
                                                               self._MAX_Y + 1)) if i == i0 - 1
                           else QPointF(max(x, x_p), min(self._real_to_window_y(0), self._MAX_Y + 1)) if i == ik
                           else QPointF(self._real_to_window_x(graph_x[i]), self._real_to_window_y(graph_y[i]))
                           for i in range(i0 - 2, ik + 1)]
            self._qp.drawPolygon(QPolygonF(points_list))

    def __find_point_coords(self, x_win):
        x_real = self._window_to_real_x(x_win)
        i = self._selectingPointGraph
        _, indx = self.__plots[i].get_nearest(x_real)[0]
        self.__selected_point.x = self._real_to_window_x(self.__plots[i].X[indx])
        self.__selected_point.y = self._real_to_window_y(self.__plots[i].Y[indx])
        self.__selected_point.i = indx

    def _recalculate_window_coords(self) -> None:
        """Пересчёт массивов оконных координат графиков"""
        super()._recalculate_window_coords()
        for plt in self.__plots:
            self.__recalculate_plot_coords(plt)

        for line in self.__auxiliary_lines:
            line.set_x_limits(self._x_axle.min, self._x_axle.max)
            line.recalculate()
            line.line = QLineF(
                self._real_to_window_x(line.X[0]), self._real_to_window_y(line.Y[0]),
                self._real_to_window_x(line.X[1]), self._real_to_window_y(line.Y[1]),
            )

    def __recalculate_plot_coords(self, plt: Plot):
        if plt.animated and not self.is_paused():
            return
        self.__find_indexes(plt)
        step = 1 if plt.accurate else max(1, int((1 + plt.index1 - plt.index0) / self.__MAX_POINTS))
        self.__recalculate_window_xy(plt, step)

    def __find_indexes(self, plot: Plot):
        """нахождение индексов начальной и конечной отображаемых точек"""
        if not self.is_animated() and (plot.X[-1] < self._x_axle.start or plot.X[0] > self._x_axle.stop):
            return
        plt_len = len(plot)

        if not plot.x_ascending:
            plot.index0 = 0
            plot.index1 = plt_len - 1
            return

        if plt_len < 3:
            return
        try:
            tmp = int(plt_len * (abs(self._x_axle.start - self._x_axle.min) / (self._x_axle.max - self._x_axle.min))) - 1
        except ZeroDivisionError:
            return
        # предположительный индекс начальной точки
        tmp = min(tmp, plt_len - 1)
        while tmp > 0 and plot.X[tmp] > self._x_axle.start:
            tmp -= 1
        if tmp < 0:
            tmp = 0

        plot.index0 = tmp

        tmp = int(plt_len * (abs(self._x_axle.stop - self._x_axle.min) /
                                 (self._x_axle.max - self._x_axle.min))) - 1
        # предположительный индекс конечной точки
        while tmp < plt_len - 1 and plot.X[tmp] < self._x_axle.stop:
            tmp += 1
        if tmp > plt_len - 1:
            tmp = plt_len - 1
        plot.index1 = tmp

    def __recalculate_window_xy(self, plt: Plot, step):
        Xwin = self.__recalculate_plot_x(plt, step)
        Ywin = self.__recalculate_plot_y(plt, step)

        length = plt.index1 - plt.index0
        if length == 0:
            return

        if plt.is_hist:
            width = Xwin[1] - Xwin[0]
            half_width = width * .5
            y_zero = self._real_to_window_y(0)
            plt.rects = [QRectF(x - half_width, y, width, y_zero - y) for x, y in zip(Xwin, Ywin)]
        else:
            if plt.draw_line and plt.pen.style() == Qt.PenStyle.SolidLine and not plt.is_filling_between():
                plt.lines = [QLineF(Xwin[i - 1], Ywin[i - 1], Xwin[i], Ywin[i]) for i in range(1, len(Xwin))]
            if plt.draw_markers or plt.pen.style() != Qt.PenStyle.SolidLine or plt.is_filling_between():
                plt.points = [QPointF(x, y) for x, y in zip(Xwin, Ywin)]

    def __recalculate_plot_x(self, plt: Plot, step):
        if self._x_axle.logarithmic:
            return [self._real_to_window_x(plt.X[i]) for i in range(plt.index0, plt.index1 + 1, step)]
        return c_recalculate_window_x(plt.X, self._MIN_X, self._get_width(), self._x_axle.real_size, self._x_axle.start, plt.index0, plt.index1 + 1, step)
    
    def __recalculate_plot_y(self, plt: Plot, step):
        if self._y_axle.logarithmic:
            return [self._real_to_window_y(plt.Y[i]) for i in range(plt.index0, plt.index1 + 1, step)]
        return c_recalculate_window_y(plt.Y, self._MIN_Y, self._get_heignt(), self._y_axle.real_size, self._y_axle.stop, plt.index0, plt.index1 + 1, step)
    
    def set_plot_linestyle(self, name: str, linestyle: Qt.PenStyle):
        for plt in self.__plots:
            if not plt.draw_line:
                return
            if plt.name == name and linestyle != plt.pen.style():
                plt.pen.setStyle(linestyle)
                self.__recalculate_plot_coords(plt)
                self._force_redraw()

    def set_plot_linewidth(self, name: str, linewidth: float):
        for plt in self.__plots:
            if not plt.draw_line:
                return
            if plt.name == name and linewidth != plt.pen.widthF():
                plt.pen.setWidthF(linewidth)
                self._force_redraw()

    def set_plot_markerwidth(self, name: str, width: float):
        for plt in self.__plots:
            if plt.name == name:
                plt.set_marker_width(width)
                self._force_redraw()

    def set_plot_markerstyle(self, name: str, style: Qt.PenCapStyle):
        for plt in self.__plots:
            if plt.name == name and plt.pen.capStyle() != style:
                plt.pen.setCapStyle(style)
                self._force_redraw()

    def plot_draw_line(self, name: str, draw: bool):
        for plt in self.__plots:
            if plt.name == name and draw != plt.draw_line:
                plt.draw_line = draw
                self.__recalculate_plot_coords(plt)
                self._force_redraw()

    def plot_draw_markers(self, name: str, draw: bool):
        for plt in self.__plots:
            if plt.name == name and draw != plt.draw_markers:
                plt.draw_markers = draw
                self.__recalculate_plot_coords(plt)
                self._force_redraw()

    def _show_extended_window(self):
        if self.__window is None:
            self.__window = CornplotWindow(self, self.__full_version)
            self.__window.point_selection_signal.connect(self.__begin_point_selection)
        self.__window.update_plot_info(self.__plots)
        self.__window.display_plot_info()
        self.__window.show()

    def mouseMoveEvent(self, a0):
        super().mouseMoveEvent(a0)

        if self._selectingPointGraph >= 0:
            self.__find_point_coords(a0.pos().x() - self._MIN_X)
            self._force_redraw()

    def mousePressEvent(self, a0):
        super().mousePressEvent(a0)

        if a0.button() == Qt.MouseButton.LeftButton:
            if self._selectingPointGraph >= 0:     # выделение точки на графике
                self.__plots[self._selectingPointGraph].selectedPoints.append(
                    SelectedPoint(
                        self._window_to_real_x(self.__selected_point.x - self._MIN_X),
                        self._window_to_real_y(self.__selected_point.y + self._OFFSET_Y_UP),
                        self.__selected_point.i
                    )
                )
                self._point_added = True
                self._pointsToSelect -= 1
                if self._pointsToSelect == 0:
                    if self.__window:
                        self.__window.set_selected_points(self.__plots[self._selectingPointGraph].selectedPoints)
                        self._selectingPointGraph = -1
                        self.__window.show()                    
                return

    def export_to_file(self, path):
        data = dict()
        data["background_color"] = self.background_color.name()
        data["plots"] = dict()
        for plt in self.__plots:
            data["plots"][plt.name] = dict()
            tmp = data["plots"][plt.name]
            tmp["color"] = plt.pen.color().name()
            tmp["linewidth"] = plt.pen.widthF()
            tmp["x"] = plt.X.tolist()
            tmp["y"] = plt.Y.tolist()
        with open(path, "wb") as f:
            pickle.dump(data, f)

    def import_from_cplt_file(self, path: str) -> None:
        if self.is_animated() and not self.__paused:
            return

        if len(self.__plots) > 0:
            self.__msgBox = QMessageBox()
            self.__msgBox.setIcon(QMessageBox.Icon.Question)
            self.__msgBox.setText("Все текущие графики будут удалены. Продолжить?")
            self.__msgBox.setWindowTitle("Импорт графиков")
            self.__msgBox.setStandardButtons(QMessageBox.StandardButton.Yes |
                                             QMessageBox.StandardButton.No)
            button = self.__msgBox.button(QMessageBox.StandardButton.Yes)
            if button:
                button.setText("Да")
            button = self.__msgBox.button(QMessageBox.StandardButton.No)
            if button:
                button.setText("Нет")

            pressed_button = self.__msgBox.exec()
            if pressed_button == QMessageBox.StandardButton.No:
                self.__msgBox.deleteLater()
                return

        try:
            with open(path, 'rb') as f:
                data: dict[str, Any] = pickle.load(f)
        except FileNotFoundError:
            return
        
        self.delete_all_plots()
        for name in data["plots"]:
            plt = data["plots"][name]
            self.add_plot(plt["x"], plt["y"], linewidth=plt["linewidth"], name=name, color=plt["color"])
        self.set_background_color(QColor(data["background_color"]))
        if self.__msgBox:
            self.__msgBox.deleteLater()
        self.update()

    def pause(self, pause: bool):
        super().pause(pause)
        if not self.is_animated():
            return
        any_save_data = any(plt.save_data for plt in self.__plots)

        if pause:
            if any_save_data:
                self._x_axle.start = min(plt.X[0] for plt in self.__plots if len(plt.X))
                self._x_axle.stop = max(plt.X[-1] for plt in self.__plots if len(plt.X))
                self._x_axle.real_size = self._x_axle.stop - self._x_axle.start
                self._update_x_borders(self._x_axle.start, self._x_axle.stop)
            self._x_axle.min = self._x_axle.start
            self._x_axle.max = self._x_axle.stop
            self._recalculate_window_coords()
            self._update_step_x()
            
        x_size = max(plt.x_size for plt in self.__plots if plt.animated)
        if self._x_axle.real_size < x_size:
            self._x_axle.real_size = x_size
            self._update_step_x()

    @Slot()
    def restart_animation(self, **kwargs) -> None:
        super().restart_animation(**kwargs)
        x_size = 10
        self._zoom_out()
        plots_to_delete = list()
        for plt in self.__plots:
            if not plt.animated:
                plots_to_delete.append(plt)
            else:
                x_size = plt.x_size
            plt.remove_all_points()

        for plt in plots_to_delete:
            self.__plots.remove(plt)
        
        if self.__window:
            self.__window.update_plot_info(self.__plots)

        self._x_axle.start = 0
        self._x_axle.real_size = x_size
        self._x_axle.stop = self._x_axle.start + self._x_axle.real_size
        self._x_axle.min = 0
        self._x_axle.max = self._x_axle.real_size
        self._update_step_x()
        self._update_x_borders(self._x_axle.start, self._x_axle.stop)

        self.pause(False)

    def set_plot_accurate(self, name: str, accurate: bool):
        for plot in self.__plots:
            if plot.name == name and plot.accurate != accurate:
                plot.accurate = accurate
                self._recalculate_window_coords()
                self._force_redraw()
                return
            
    def set_dark(self, dark: bool):
        super().set_dark(dark)
        for plt in self.__plots:
            plt.set_dark(dark)

    def create_point(self, name: str, color: QColor | str | int, size=5.0, shape="round"):
        self.__points[name] = Point(name, QColor(color), size, shape)

    def delete_point(self, name: str):
        try:
            self.__points.pop(name)
        except KeyError:
            pass

    def delete_all_points(self):
        self.__points.clear()

    def draw_point(self, name: str, x: float, y: float, text=""):
        if name in self.__points:
            self.__points[name].setX(x)
            self.__points[name].setY(y)
            self.__points[name].text = text
            self.update()

    def __draw_points(self):
        font = QFont("Consolas, Courier New", 12)
        self._qp.setFont(font)
        metr = QFontMetrics(font)

        for point in self.__points.values():
            self._qp.setPen(point.pen)
            xwin, ywin = self._real_to_window_x(point.x()), self._real_to_window_y(point.y())
            self._qp.drawPoint(QPointF(xwin, ywin))
            text_width = metr.size(0, point.text).width()
            text_height = metr.size(0, point.text).height()
            self._qp.drawText(QRectF(xwin - text_width / 2, ywin - text_height * 3 / 2, text_width, text_height),
                                Qt.AlignmentFlag.AlignCenter, point.text)

    @Slot(bool)
    def enable_auxiliary_lines(self, enable: bool):
        if self.__draw_aux_lines != enable:
            self._force_redraw()
        self.__draw_aux_lines = enable

    def set_legend_font(self, font: QFont):
        for plt in self.__plots:
            plt.set_legend_font(font)
