import multiprocessing
import sys

if __name__ == "__main__":          # bắt buộc: tiến trình con (phân tích song song) nạp lại module này
    multiprocessing.freeze_support()
    from .app import main
    sys.exit(main())
